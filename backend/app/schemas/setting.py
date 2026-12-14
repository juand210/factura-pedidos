from pydantic import BaseModel, Field


class CompanySettings(BaseModel):
    """Parámetros de SAI de la empresa. Los usa la web y el migrador los lee en cada ciclo."""
    invoice_doc_type: str = Field("", max_length=5)       # tipo de factura por defecto (TIPDOC, TIPO = 'FA')
    order_doc_type: str = Field("", max_length=5)         # tipo de pedido por defecto (TIPDOC, TIPO = 'PE')
    price_list: str = Field("PRICE", max_length=10)       # lista de precios que propone la web
    warehouse: str = Field("", max_length=10)             # bodega si el tipo no tiene bodega en FATIPDOC
    stock_warehouses: list[str] = Field(default_factory=list, max_length=100)  # bodegas del "Disponible"; vacío = todas
    credit_classes: list[str] = Field(default_factory=lambda: ["CR"], max_length=20)  # FOR_PAGO.CLASE a crédito
    sai_user: str = Field("ADMIN", max_length=10)         # ID_USUARIO si el tipo no está en FATIPDOC
    receivable_type: str = Field("CC", max_length=5)      # tipo de cartera por defecto
    move_inventory: bool = True                           # las facturas mueven el kardex (ITEMACT)
