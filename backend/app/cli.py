"""Utilidades de línea de comandos (multiempresa).

    python -m app.cli init-db                                  # tablas de public y de todas las empresas
    python -m app.cli create-superadmin soporte                # usuario de /admin
    python -m app.cli create-tenant --code demo --name "Demo" [--schema pruebas] [--demo]
    python -m app.cli create-user demo admin --full-name "Administrador"
    python -m app.cli seed-demo demo                           # catálogos de prueba en una empresa
"""
import argparse
import getpass
import os
import sys
from decimal import Decimal

from app.database import PlatformAdmin, init_db, init_public, public_session, session_for, tenant_schemas
from app.models import Item, PaymentMethod, ThirdParty, User
from app.security import hash_password
from app.tenancy import create_tenant, set_migrator_key, tenant_by_code


def ask_password() -> str:
    # Instalación desatendida: la clave puede venir en APP_CLI_PASSWORD (no queda en la línea de comandos)
    password = os.environ.get("APP_CLI_PASSWORD")
    if password:
        if len(password) < 8:
            sys.exit("La contraseña debe tener al menos 8 caracteres")
        return password
    password = getpass.getpass("Contraseña: ")
    if len(password) < 8:
        sys.exit("La contraseña debe tener al menos 8 caracteres")
    if password != getpass.getpass("Confirmar contraseña: "):
        sys.exit("Las contraseñas no coinciden")
    return password


def tenant_schema(code: str) -> str:
    with public_session() as db:
        tenant = tenant_by_code(db, code)
    if tenant is None:
        sys.exit(f"No existe la empresa {code}")
    return tenant.schema_name


def create_superadmin(username: str) -> None:
    password = ask_password()
    with public_session() as db:
        admin = db.query(PlatformAdmin).filter(PlatformAdmin.username == username).first()
        if admin:
            admin.hashed_password = hash_password(password)
            admin.is_active = True
            print(f"Superadministrador '{username}' actualizado")
        else:
            db.add(PlatformAdmin(username=username, hashed_password=hash_password(password)))
            print(f"Superadministrador '{username}' creado")
        db.commit()


def new_tenant(code: str, name: str, schema: str | None, is_demo: bool, key_env: str | None) -> None:
    with public_session() as db:
        try:
            tenant = create_tenant(db, code, name, schema=schema, is_demo=is_demo)
        except ValueError as e:
            sys.exit(str(e))
        # --key-env: reutiliza una clave existente (p. ej. la del migrador ya instalado)
        if key_env:
            key = os.environ.get(key_env)
            if not key:
                sys.exit(f"La variable de entorno {key_env} está vacía")
            set_migrator_key(tenant, key)
        db.commit()
        print(f"Empresa '{tenant.code}' creada en el esquema {tenant.schema_name}")
        if not key_env:
            print("La clave del migrador se genera desde /admin (Generar clave)")


def create_user(code: str, username: str, full_name: str) -> None:
    schema = tenant_schema(code)
    password = ask_password()
    with session_for(schema) as db:
        user = db.query(User).filter(User.username == username).first()
        # Los usuarios creados por consola son administradores de su empresa
        if user:
            user.hashed_password = hash_password(password)
            user.full_name = full_name or user.full_name
            user.is_active = True
            user.is_admin = True
            print(f"Usuario administrador '{username}' actualizado en {code}")
        else:
            db.add(User(username=username, full_name=full_name, hashed_password=hash_password(password), is_admin=True))
            print(f"Usuario administrador '{username}' creado en {code}")
        db.commit()


def seed_demo(code: str) -> None:
    with session_for(tenant_schema(code)) as db:
        if not db.query(Item).first():
            db.add_all([
                Item(code="P001", name="Servicio de consultoría (hora)", unit_price=Decimal("120000"), tax_rate=Decimal("19")),
                Item(code="P002", name="Licencia software mensual", unit_price=Decimal("85000"), tax_rate=Decimal("19")),
                Item(code="P003", name="Soporte técnico", unit_price=Decimal("60000"), tax_rate=Decimal("19")),
                Item(code="P004", name="Capacitación", unit_price=Decimal("250000"), tax_rate=Decimal("0")),
            ])
        if not db.query(ThirdParty).first():
            db.add_all([
                ThirdParty(identification="900123456", name="Comercializadora Andina SAS", email="compras@andina.test", phone="6011234567"),
                ThirdParty(identification="800987654", name="Distribuciones del Valle LTDA", email="pagos@delvalle.test"),
                ThirdParty(identification="1020304050", name="Laura Gómez", phone="3001234567"),
            ])
        if not db.query(PaymentMethod).first():
            db.add_all([
                PaymentMethod(code="EF", name="Efectivo"),
                PaymentMethod(code="TR", name="Transferencia"),
                PaymentMethod(code="TC", name="Tarjeta"),
            ])
        db.commit()
    print("Datos de prueba cargados")


def main() -> None:
    parser = argparse.ArgumentParser(prog=os.environ.get("APP_CLI_PROG", "python -m app.cli"))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init-db", help="Crear las tablas de public y de todas las empresas")
    sa = sub.add_parser("create-superadmin", help="Crear o actualizar un superadministrador (/admin)")
    sa.add_argument("username")
    ct = sub.add_parser("create-tenant", help="Crear una empresa (y su esquema)")
    ct.add_argument("--code", required=True)
    ct.add_argument("--name", required=True)
    ct.add_argument("--schema", help="Esquema existente a reutilizar (por defecto el nombre: espacios -> _)")
    ct.add_argument("--demo", action="store_true")
    ct.add_argument("--key-env", help="Variable de entorno con la clave del migrador a reutilizar")
    cu = sub.add_parser("create-user", help="Crear o actualizar un administrador de una empresa")
    cu.add_argument("tenant")
    cu.add_argument("username")
    cu.add_argument("--full-name", default="")
    sd = sub.add_parser("seed-demo", help="Cargar catálogos de prueba en una empresa")
    sd.add_argument("tenant")
    args = parser.parse_args()

    init_public()
    if args.command == "init-db":
        for schema in tenant_schemas():
            init_db(schema)
            print(f"Esquema {schema}: tablas listas")
    elif args.command == "create-superadmin":
        create_superadmin(args.username.strip())
    elif args.command == "create-tenant":
        new_tenant(args.code, args.name, args.schema, args.demo, args.key_env)
    elif args.command == "create-user":
        create_user(args.tenant, args.username.strip(), args.full_name)
    elif args.command == "seed-demo":
        seed_demo(args.tenant)


if __name__ == "__main__":
    main()
