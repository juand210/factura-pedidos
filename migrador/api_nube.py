"""Cliente HTTP de la API de sincronización del backend (/api/sync). Solo librería estándar."""
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request

CHUNK = 500  # registros por envío de catálogos


class NubeError(Exception):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class NubeClient:
    def __init__(self, url: str, api_key: str, timeout: int = 30):
        self.base = url.rstrip("/") + "/api/sync"
        self.api_key = api_key
        self.timeout = timeout
        self.ssl_ctx = ssl.create_default_context()

    def _request(self, method: str, path: str, body=None, params=None):
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body, default=str).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "X-API-Key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "migrador-sai/1.0",
        })
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self.ssl_ctx) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = json.loads(e.read()).get("detail", "")
            except Exception:
                pass
            if isinstance(detail, list):  # errores de validación de FastAPI
                detail = "; ".join(f"{'.'.join(map(str, d.get('loc', [])))}: {d.get('msg')}" for d in detail)
            raise NubeError(f"HTTP {e.code} en {path}: {detail or e.reason}", e.code) from None
        except urllib.error.URLError as e:
            raise NubeError(f"No se pudo conectar con la nube ({self.base}): {e.reason}") from None
        except TimeoutError:
            raise NubeError(f"La nube no respondió en {self.timeout} s ({path})") from None

    def ping(self) -> dict:
        return self._request("GET", "/ping")

    def settings(self) -> dict:
        """Parámetros de SAI configurados en la web (tipos por defecto, lista de precios, bodegas...)."""
        return self._request("GET", "/settings")

    def upsert(self, kind: str, rows: list[dict]) -> dict:
        """kind: third-parties | items | payment-methods. Envía en lotes y suma los resultados."""
        total = {"received": 0, "created": 0, "updated": 0, "unchanged": 0, "not_found": 0}
        for i in range(0, len(rows), CHUNK):
            res = self._request("POST", f"/{kind}", {"items": rows[i:i + CHUNK]})
            for k in total:
                total[k] += res.get(k, 0)
        return total

    def stock(self, rows: list[dict]) -> dict:
        """Existencias [{code, stock}] (solo las que cambiaron), en lotes."""
        total = {"received": 0, "updated": 0, "not_found": 0}
        missing = []  # códigos que la web aún no tiene
        for i in range(0, len(rows), 2000):
            res = self._request("POST", "/stock", {"items": rows[i:i + 2000]})
            for k in total:
                total[k] += res.get(k, 0)
            missing += res.get("missing") or []
        return {**total, "missing": missing}

    def pending_invoices(self, limit: int = 20, after_id: int = 0) -> list[dict]:
        return self._request("GET", "/invoices/pending", params={"limit": limit, "after_id": after_id})

    def report(self, invoice_id: int, success: bool, document_ref: str | None = None, message: str | None = None):
        return self._request("POST", f"/invoices/{invoice_id}/result",
                             {"success": success, "document_ref": document_ref, "message": (message or "")[:2000] or None})

    def receivables(self, rows: list[dict]) -> dict:
        """Cartera completa: el primer lote (reset) reemplaza la anterior en la nube."""
        total = {"received": 0, "created": 0, "updated": 0, "unchanged": 0, "not_found": 0}
        for i in range(0, max(len(rows), 1), 2000):
            # final: la web actualiza el saldo de las facturas solo con la cartera completa
            res = self._request("POST", "/receivables", {"items": rows[i:i + 2000], "reset": i == 0,
                                                         "final": i + 2000 >= len(rows)})
            total["received"] += res.get("received", 0)
            total["created"] += res.get("saved", 0)
            total["not_found"] += res.get("not_found", 0)
        return total

    # ── Vendedores creados o modificados en la web ───────────────────────────
    def pending_salesmen(self) -> list[dict]:
        return self._request("GET", "/salesmen/pending")

    def report_salesman(self, code: int, success: bool, message: str | None = None):
        return self._request("POST", f"/salesmen/{code}/result",
                             {"success": success, "message": (message or "")[:2000] or None})

    # ── Pedidos ───────────────────────────────────────────────────────────────
    def pending_orders(self, limit: int = 20, after_id: int = 0) -> list[dict]:
        return self._request("GET", "/orders/pending", params={"limit": limit, "after_id": after_id})

    def report_order(self, order_id: int, success: bool, sai_type: str | None = None, sai_number: int | None = None,
                     message: str | None = None):
        ref = f"{sai_type}-{sai_number}" if success else None
        return self._request("POST", f"/orders/{order_id}/result", {
            "success": success, "document_ref": ref, "sai_type": sai_type, "sai_number": sai_number,
            "message": (message or "")[:2000] or None})
