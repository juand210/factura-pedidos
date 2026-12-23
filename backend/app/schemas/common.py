import re
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, PlainSerializer

# Pydantic serializa Decimal como texto en JSON; el frontend trabaja con números
Money = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]

# Los mensajes del migrador nombran el sistema contable y sus tablas: en la web se muestran sin esos nombres
_TABLES = r"(?:PEDIDOE|PEDIDOD|PEDFACT|FATIPDOC|TIPDOC|ITEMACT|OEDET|FOR_PAGO|CARPRO|SHIPTO|BODEGAS|VENDEDOR|CUST|ITEM|OE)"
_REPLACEMENTS = [
    (re.compile(rf"\s*\({_TABLES}(?:\.\w+)?(?:\s*/\s*{_TABLES})*\)"), ""),
    (re.compile(rf"\ben {_TABLES}(?:\.\w+)?\b"), "en el sistema contable"),
    (re.compile(rf"\bde {_TABLES}(?:\.\w+)?\b"), "del sistema contable"),
    (re.compile(r"\ba SAI(?:\s?OPEN)?\b", re.I), "al sistema contable"),
    (re.compile(r"\bde SAI(?:\s?OPEN)?\b", re.I), "del sistema contable"),
    (re.compile(r"\bSAI(?:\s?OPEN)?\b", re.I), "el sistema contable"),
]


def public_text(value: str | None) -> str | None:
    for pattern, new in _REPLACEMENTS if value else []:
        value = pattern.sub(new, value)
    return value


PublicText = Annotated[str | None, AfterValidator(public_text)]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)
