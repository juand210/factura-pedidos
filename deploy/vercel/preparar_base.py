"""Prepara la base de datos nueva de Neon para Vercel (lo ejecuta preparar-base.bat).

Crea las tablas, la primera empresa con su administrador y el superadministrador de /admin.
Se puede repetir: lo que ya existe no se duplica (las claves se actualizan).
"""
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2] / "backend"


def ask(text: str, default: str = "") -> str:
    value = input(f"{text}{f' [{default}]' if default else ''}: ").strip()
    return value or default


def cli(*args: str, retries: int = 1) -> None:
    for attempt in range(retries):
        if subprocess.run([sys.executable, "-m", "app.cli", *args], cwd=BACKEND).returncode == 0:
            return
        if attempt + 1 < retries:
            print("Intente de nuevo.")
    sys.exit("ERROR: no se pudo completar. Revise el mensaje de arriba y vuelva a ejecutar preparar-base.bat")


def clean_url(raw: str) -> str:
    # Neon también ofrece copiarla como: psql 'postgresql://...'
    found = re.search(r"postgres(?:ql)?://[^\s'\"]+", raw)
    if not found:
        sys.exit("ERROR: no es una cadena de conexión (debe empezar por postgresql://)")
    return found.group(0)


def main() -> None:
    print("Pegue la cadena de conexión de la base NUEVA de Neon (Dashboard > Connect).")
    url = clean_url(os.environ.get("NEON_DATABASE_URL") or input("DATABASE_URL: "))
    # Las variables de entorno tienen prioridad sobre backend/.env (la base local no se toca)
    os.environ.update(DATABASE_URL=url, DB_SERVERLESS="true", SECRET_KEY=secrets.token_urlsafe(64),
                      PYTHONUTF8="1")

    import psycopg
    try:
        with psycopg.connect(url, connect_timeout=20) as conn:
            exists = conn.execute("SELECT to_regclass('public.tenants') IS NOT NULL").fetchone()[0]
            tenants = [r[0] for r in conn.execute("SELECT code FROM public.tenants ORDER BY code")] if exists else []
            info = conn.info
            print(f"\nConectado a {info.host} / {info.dbname} (PostgreSQL {info.server_version // 10000})")
    except psycopg.Error as e:
        sys.exit(f"ERROR: no se pudo conectar: {e}")
    if tenants:
        # Evita modificar por error la base de otro proyecto
        print(f"ATENCIÓN: esta base ya tiene empresas: {', '.join(tenants)}")
        if ask("Si es la base correcta escriba SI para continuar").upper() != "SI":
            sys.exit("Cancelado: no se cambió nada.")

    print("\n[1/4] Tablas...")
    cli("init-db")

    print("\n[2/4] Empresa")
    code = ask("Código de la empresa (va en la dirección web)", "demo").lower()
    if code in tenants:
        print(f"La empresa {code} ya existe")
    else:
        name = ask("Nombre de la empresa", "Demo")
        demo = ask("¿Cargar datos de prueba? (S/N)", "S").upper().startswith("S")
        cli("create-tenant", "--code", code, "--name", name, *(["--demo"] if demo else []))
        if demo:
            cli("seed-demo", code)

    print("\n[3/4] Administrador de la empresa (mínimo 8 caracteres; la clave no se ve al escribir)")
    cli("create-user", code, ask("Usuario", "admin"), "--full-name", "Administrador", retries=3)

    print("\n[4/4] Superadministrador de /admin (mínimo 8 caracteres)")
    cli("create-superadmin", ask("Usuario", "soporte"), retries=3)

    print(f"\nBase lista. Cuando la web esté publicada entre a https://<su-web>.vercel.app/{code}")


if __name__ == "__main__":
    main()
