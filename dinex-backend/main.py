"""
Dinex Report Backend — FastAPI + Oracle
Nexocorp 2026
"""
import os
import json
from datetime import date, datetime
from typing import Optional
from contextlib import asynccontextmanager

import oracledb
import pandas as pd
from fastapi import FastAPI, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv

load_dotenv()

# ── CONFIG ──────────────────────────────────────────────
DB_USER     = os.getenv("DB_USER", "higarcia")
DB_PASS     = os.getenv("DB_PASS", "higarcia")
DB_HOST     = os.getenv("DB_HOST", "10.1.100.19")
DB_PORT     = int(os.getenv("DB_PORT", "1521"))
DB_SERVICE  = os.getenv("DB_SERVICE", "central")

# Pool de conexiones
pool: oracledb.ConnectionPool = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global pool
    try:
        pool = oracledb.create_pool(
            user=DB_USER,
            password=DB_PASS,
            dsn=f"{DB_HOST}:{DB_PORT}/{DB_SERVICE}",
            min=1, max=5, increment=1
        )
        print(f"✓ Pool Oracle conectado → {DB_HOST}:{DB_PORT}/{DB_SERVICE}")
    except Exception as e:
        print(f"✗ Error conectando Oracle: {e}")
        pool = None
    yield
    if pool:
        pool.close()

app = FastAPI(title="Dinex Report API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── UTILS ────────────────────────────────────────────────
def get_conn():
    if not pool:
        raise HTTPException(503, "Base de datos no disponible")
    return pool.acquire()

def df_to_json(df: pd.DataFrame) -> list:
    """Convierte DataFrame a lista de dicts serializable."""
    return json.loads(df.to_json(orient="records", date_format="iso", force_ascii=False))

def run_query(sql: str, params: dict = None) -> pd.DataFrame:
    with get_conn() as conn:
        return pd.read_sql(sql, conn, params=params)

# ── HEALTH ────────────────────────────────────────────────
@app.get("/health")
def health():
    try:
        run_query("SELECT 1 FROM DUAL")
        return {"status": "ok", "oracle": "connected"}
    except Exception as e:
        return {"status": "degraded", "oracle": str(e)}

# ── RESUMEN MENSUAL ───────────────────────────────────────
@app.get("/api/resumen")
def get_resumen(
    negocio: str = Query(..., description="FA o AM"),
    fecha_ini: str = Query(..., description="YYYY-MM-DD"),
    fecha_fin: str = Query(..., description="YYYY-MM-DD"),
):
    """
    KPIs agregados por mes para el rango dado.
    Replica la hoja 'Resumen' del EXE.
    """
    sql = """
    SELECT
        EXTRACT(YEAR FROM FECHA)                        AS ANO,
        INITCAP(TO_CHAR(FECHA, 'MONTH', 'NLS_DATE_LANGUAGE=SPANISH')) AS MES,
        EXTRACT(MONTH FROM FECHA)                       AS MES_NUM,
        SUM(VENTA)                                      AS VENTA,
        SUM(CANTIDAD)                                   AS UNIDADES,
        COUNT(DISTINCT NO_FACTU)                        AS TRANSACCIONES,
        ROUND(SUM(VENTA) / NULLIF(COUNT(DISTINCT NO_FACTU), 0), 2) AS TKP,
        ROUND(SUM(CANTIDAD) / NULLIF(COUNT(DISTINCT NO_FACTU), 0), 2) AS UPT,
        COUNT(DISTINCT NO_CLIENTE)                      AS CLIENTEUNICO,
        ROUND(SUM(VENTA) / NULLIF(SUM(CANTIDAD), 0), 2) AS PP
    FROM REPORTEDINEXCUBO
    WHERE NEGOCIO = :negocio
      AND FECHA >= TO_DATE(:fecha_ini, 'YYYY-MM-DD')
      AND FECHA <= TO_DATE(:fecha_fin, 'YYYY-MM-DD')
      AND IND_ANU_DEV IS NULL
      AND (KEY_ORIGEN LIKE '%SHOPIFY%' OR KEY_ORIGEN LIKE '%POS_ECOMMERCE%')
    GROUP BY
        EXTRACT(YEAR FROM FECHA),
        INITCAP(TO_CHAR(FECHA, 'MONTH', 'NLS_DATE_LANGUAGE=SPANISH')),
        EXTRACT(MONTH FROM FECHA)
    ORDER BY ANO, MES_NUM
    """
    df = run_query(sql, {"negocio": negocio, "fecha_ini": fecha_ini, "fecha_fin": fecha_fin})
    return df_to_json(df)

# ── VENTA DIARIA ──────────────────────────────────────────
@app.get("/api/venta-dia")
def get_venta_dia(
    negocio: str = Query(...),
    canal: str = Query("ecom", description="ecom | agreg | cc"),
    fecha_ini: str = Query(...),
    fecha_fin: str = Query(...),
    bodega: Optional[str] = None,
    envio: Optional[str] = None,
    pago: Optional[str] = None,
):
    """Venta, transacciones y unidades por día."""
    canal_filter = {
        "ecom":  "AND (KEY_ORIGEN LIKE '%SHOPIFY%' OR KEY_ORIGEN LIKE '%POS_ECOMMERCE%')",
        "agreg": "AND KEY_ORIGEN LIKE '%MARKETPLACE%'",
        "cc":    "AND KEY_ORIGEN LIKE '%CONTACT%' OR CHECK_FARMAMOVIL IN ('S','T')",
    }.get(canal, "")

    extra = ""
    params = {"negocio": negocio, "fecha_ini": fecha_ini, "fecha_fin": fecha_fin}
    if bodega:
        extra += " AND BODEGA = :bodega"
        params["bodega"] = bodega
    if envio:
        extra += " AND TIPO_ENVIO = :envio"
        params["envio"] = envio
    if pago:
        extra += " AND METODO_PAGO = :pago"
        params["pago"] = pago

    sql = f"""
    SELECT
        TRUNC(FECHA)                                    AS FECHA,
        INITCAP(TO_CHAR(FECHA, 'MONTH', 'NLS_DATE_LANGUAGE=SPANISH')) AS MES,
        SUM(VENTA)                                      AS VENTA,
        SUM(CANTIDAD)                                   AS UNIDADES,
        COUNT(DISTINCT NO_FACTU)                        AS TRANSACCIONES
    FROM REPORTEDINEXCUBO
    WHERE NEGOCIO = :negocio
      AND FECHA >= TO_DATE(:fecha_ini, 'YYYY-MM-DD')
      AND FECHA <= TO_DATE(:fecha_fin, 'YYYY-MM-DD')
      AND IND_ANU_DEV IS NULL
      {canal_filter}
      {extra}
    GROUP BY TRUNC(FECHA), INITCAP(TO_CHAR(FECHA, 'MONTH', 'NLS_DATE_LANGUAGE=SPANISH'))
    ORDER BY TRUNC(FECHA)
    """
    df = run_query(sql, params)
    return df_to_json(df)

# ── TOP PRODUCTOS ─────────────────────────────────────────
@app.get("/api/top-productos")
def get_top_productos(
    negocio: str = Query(...),
    canal: str = Query("ecom"),
    fecha_ini: str = Query(...),
    fecha_fin: str = Query(...),
    mes: Optional[str] = None,
    bodega: Optional[str] = None,
    limite: int = Query(10, ge=1, le=50),
):
    """Top N productos por venta."""
    canal_filter = {
        "ecom":  "AND (KEY_ORIGEN LIKE '%SHOPIFY%' OR KEY_ORIGEN LIKE '%POS_ECOMMERCE%')",
        "agreg": "AND KEY_ORIGEN LIKE '%MARKETPLACE%'",
        "cc":    "AND (KEY_ORIGEN LIKE '%CONTACT%' OR CHECK_FARMAMOVIL IN ('S','T'))",
    }.get(canal, "")

    params = {"negocio": negocio, "fecha_ini": fecha_ini, "fecha_fin": fecha_fin, "limite": limite}
    extra = ""
    if mes:
        extra += " AND INITCAP(TO_CHAR(FECHA, 'MONTH', 'NLS_DATE_LANGUAGE=SPANISH')) = :mes"
        params["mes"] = mes
    if bodega:
        extra += " AND BODEGA = :bodega"
        params["bodega"] = bodega

    sql = f"""
    SELECT * FROM (
        SELECT
            NO_ARTI,
            DESCRICION,
            DESCRIPCION_CAT1,
            SUM(VENTA)                      AS VENTA,
            SUM(CANTIDAD)                   AS UNIDADES,
            COUNT(DISTINCT NO_FACTU)        AS TRANSACCIONES
        FROM REPORTEDINEXCUBO
        WHERE NEGOCIO = :negocio
          AND FECHA >= TO_DATE(:fecha_ini, 'YYYY-MM-DD')
          AND FECHA <= TO_DATE(:fecha_fin, 'YYYY-MM-DD')
          AND IND_ANU_DEV IS NULL
          AND DESCRICION NOT LIKE '%delivery%'
          AND DESCRICION NOT LIKE '%DELIVERY%'
          {canal_filter}
          {extra}
        GROUP BY NO_ARTI, DESCRICION, DESCRIPCION_CAT1
        ORDER BY SUM(VENTA) DESC
    ) WHERE ROWNUM <= :limite
    """
    df = run_query(sql, params)
    return df_to_json(df)

# ── CIUDADES ──────────────────────────────────────────────
@app.get("/api/ciudades")
def get_ciudades(
    negocio: str = Query(...),
    canal: str = Query("ecom"),
    fecha_ini: str = Query(...),
    fecha_fin: str = Query(...),
    mes: Optional[str] = None,
):
    canal_filter = {
        "ecom":  "AND (KEY_ORIGEN LIKE '%SHOPIFY%' OR KEY_ORIGEN LIKE '%POS_ECOMMERCE%')",
        "agreg": "AND KEY_ORIGEN LIKE '%MARKETPLACE%'",
        "cc":    "AND (KEY_ORIGEN LIKE '%CONTACT%' OR CHECK_FARMAMOVIL IN ('S','T'))",
    }.get(canal, "")

    params = {"negocio": negocio, "fecha_ini": fecha_ini, "fecha_fin": fecha_fin}
    extra = ""
    if mes:
        extra += " AND INITCAP(TO_CHAR(FECHA, 'MONTH', 'NLS_DATE_LANGUAGE=SPANISH')) = :mes"
        params["mes"] = mes

    sql = f"""
    SELECT
        CIUDAD,
        SUM(VENTA)              AS VENTA,
        COUNT(DISTINCT NO_FACTU) AS TRANSACCIONES,
        SUM(CANTIDAD)           AS UNIDADES
    FROM REPORTEDINEXCUBO
    WHERE NEGOCIO = :negocio
      AND FECHA >= TO_DATE(:fecha_ini, 'YYYY-MM-DD')
      AND FECHA <= TO_DATE(:fecha_fin, 'YYYY-MM-DD')
      AND IND_ANU_DEV IS NULL
      {canal_filter}
      {extra}
    GROUP BY CIUDAD
    ORDER BY SUM(VENTA) DESC
    """
    df = run_query(sql, params)
    return df_to_json(df)

# ── CATEGORÍAS ────────────────────────────────────────────
@app.get("/api/categorias")
def get_categorias(
    negocio: str = Query(...),
    canal: str = Query("ecom"),
    fecha_ini: str = Query(...),
    fecha_fin: str = Query(...),
):
    canal_filter = {
        "ecom":  "AND (KEY_ORIGEN LIKE '%SHOPIFY%' OR KEY_ORIGEN LIKE '%POS_ECOMMERCE%')",
        "agreg": "AND KEY_ORIGEN LIKE '%MARKETPLACE%'",
        "cc":    "AND (KEY_ORIGEN LIKE '%CONTACT%' OR CHECK_FARMAMOVIL IN ('S','T'))",
    }.get(canal, "")

    sql = f"""
    SELECT
        DESCRIPCION_CAT1,
        SUM(VENTA)              AS VENTA,
        COUNT(DISTINCT NO_FACTU) AS TRANSACCIONES,
        SUM(CANTIDAD)           AS UNIDADES,
        ROUND(SUM(VENTA)/NULLIF(COUNT(DISTINCT NO_FACTU),0),2) AS TKP
    FROM REPORTEDINEXCUBO
    WHERE NEGOCIO = :negocio
      AND FECHA >= TO_DATE(:fecha_ini, 'YYYY-MM-DD')
      AND FECHA <= TO_DATE(:fecha_fin, 'YYYY-MM-DD')
      AND IND_ANU_DEV IS NULL
      AND DESCRIPCION_CAT1 IS NOT NULL
      {canal_filter}
    GROUP BY DESCRIPCION_CAT1
    ORDER BY SUM(VENTA) DESC
    """
    df = run_query(sql, {"negocio": negocio, "fecha_ini": fecha_ini, "fecha_fin": fecha_fin})
    return df_to_json(df)

# ── PARTICIPACIÓN ─────────────────────────────────────────
@app.get("/api/participacion")
def get_participacion(
    negocio: str = Query(...),
    canal: str = Query("ecom"),
    fecha_ini: str = Query(...),
    fecha_fin: str = Query(...),
):
    canal_filter = {
        "ecom":  "AND (KEY_ORIGEN LIKE '%SHOPIFY%' OR KEY_ORIGEN LIKE '%POS_ECOMMERCE%')",
        "agreg": "AND KEY_ORIGEN LIKE '%MARKETPLACE%'",
        "cc":    "AND (KEY_ORIGEN LIKE '%CONTACT%' OR CHECK_FARMAMOVIL IN ('S','T'))",
    }.get(canal, "")

    sql = f"""
    SELECT
        'TURNO'                 AS TIPO,
        TURNO                   AS CATEGORIA,
        COUNT(DISTINCT NO_FACTU) AS PEDIDOS,
        ROUND(COUNT(DISTINCT NO_FACTU) * 100.0 /
            SUM(COUNT(DISTINCT NO_FACTU)) OVER (), 2) AS PARTICIPACION
    FROM REPORTEDINEXCUBO
    WHERE NEGOCIO = :negocio
      AND FECHA >= TO_DATE(:fecha_ini, 'YYYY-MM-DD')
      AND FECHA <= TO_DATE(:fecha_fin, 'YYYY-MM-DD')
      AND IND_ANU_DEV IS NULL
      AND TURNO IS NOT NULL
      {canal_filter}
    GROUP BY TURNO
    UNION ALL
    SELECT
        'TIPO_ENVIO'            AS TIPO,
        TIPO_ENVIO              AS CATEGORIA,
        COUNT(DISTINCT NO_FACTU) AS PEDIDOS,
        ROUND(COUNT(DISTINCT NO_FACTU) * 100.0 /
            SUM(COUNT(DISTINCT NO_FACTU)) OVER (), 2) AS PARTICIPACION
    FROM REPORTEDINEXCUBO
    WHERE NEGOCIO = :negocio
      AND FECHA >= TO_DATE(:fecha_ini, 'YYYY-MM-DD')
      AND FECHA <= TO_DATE(:fecha_fin, 'YYYY-MM-DD')
      AND IND_ANU_DEV IS NULL
      AND TIPO_ENVIO IS NOT NULL
      {canal_filter}
    GROUP BY TIPO_ENVIO
    ORDER BY TIPO, PARTICIPACION DESC
    """
    df = run_query(sql, {"negocio": negocio, "fecha_ini": fecha_ini, "fecha_fin": fecha_fin})
    return df_to_json(df)

# ── BODEGAS ───────────────────────────────────────────────
@app.get("/api/bodegas")
def get_bodegas(negocio: str = Query(...)):
    sql = """
    SELECT DISTINCT BODEGA, DESCRIPCION
    FROM REPORTEDINEXCUBO
    WHERE NEGOCIO = :negocio
      AND BODEGA IS NOT NULL
    ORDER BY BODEGA
    """
    df = run_query(sql, {"negocio": negocio})
    return df_to_json(df)

# ── CAMPAÑA (filtro por SKUs) ─────────────────────────────
@app.post("/api/campana")
def get_campana(body: dict):
    """
    body: {
      negocio: str,
      canal: str,
      fecha_ini: str,
      fecha_fin: str,
      skus: list[str]
    }
    """
    negocio  = body.get("negocio", "FA")
    canal    = body.get("canal", "ecom")
    fecha_ini = body.get("fecha_ini")
    fecha_fin = body.get("fecha_fin")
    skus     = body.get("skus", [])

    if not skus:
        raise HTTPException(400, "Se requiere al menos un SKU")

    canal_filter = {
        "ecom":  "AND (KEY_ORIGEN LIKE '%SHOPIFY%' OR KEY_ORIGEN LIKE '%POS_ECOMMERCE%')",
        "agreg": "AND KEY_ORIGEN LIKE '%MARKETPLACE%'",
        "cc":    "AND (KEY_ORIGEN LIKE '%CONTACT%' OR CHECK_FARMAMOVIL IN ('S','T'))",
    }.get(canal, "")

    # Bind variables para los SKUs
    sku_binds = {f"sku{i}": s for i, s in enumerate(skus)}
    sku_placeholders = ", ".join([f":sku{i}" for i in range(len(skus))])

    sql = f"""
    SELECT
        SUM(VENTA)                                          AS VENTA,
        COUNT(DISTINCT NO_FACTU)                            AS TRANSACCIONES,
        SUM(CANTIDAD)                                       AS UNIDADES,
        COUNT(DISTINCT NO_CLIENTE)                          AS CLIENTES,
        ROUND(SUM(VENTA)/NULLIF(COUNT(DISTINCT NO_FACTU),0),2) AS TKP,
        ROUND(SUM(CANTIDAD)/NULLIF(COUNT(DISTINCT NO_FACTU),0),2) AS UPT
    FROM REPORTEDINEXCUBO
    WHERE NEGOCIO = :negocio
      AND FECHA >= TO_DATE(:fecha_ini, 'YYYY-MM-DD')
      AND FECHA <= TO_DATE(:fecha_fin, 'YYYY-MM-DD')
      AND IND_ANU_DEV IS NULL
      AND NO_ARTI IN ({sku_placeholders})
      {canal_filter}
    """
    params = {"negocio": negocio, "fecha_ini": fecha_ini, "fecha_fin": fecha_fin, **sku_binds}
    df = run_query(sql, params)

    # Top 5 productos de la campaña
    sql_top = f"""
    SELECT * FROM (
        SELECT
            DESCRICION,
            SUM(VENTA) AS VENTA,
            SUM(CANTIDAD) AS UNIDADES
        FROM REPORTEDINEXCUBO
        WHERE NEGOCIO = :negocio
          AND FECHA >= TO_DATE(:fecha_ini, 'YYYY-MM-DD')
          AND FECHA <= TO_DATE(:fecha_fin, 'YYYY-MM-DD')
          AND IND_ANU_DEV IS NULL
          AND NO_ARTI IN ({sku_placeholders})
          {canal_filter}
        GROUP BY DESCRICION
        ORDER BY SUM(VENTA) DESC
    ) WHERE ROWNUM <= 5
    """
    df_top = run_query(sql_top, params)

    result = df_to_json(df)[0] if len(df) else {}
    result["top5"] = df_to_json(df_top)
    return result

# ── OPCIONES DE FILTRO ────────────────────────────────────
@app.get("/api/filtros")
def get_filtros(negocio: str = Query(...)):
    """Devuelve los valores únicos para los dropdowns."""
    sql = """
    SELECT DISTINCT
        TIPO_ENVIO,
        METODO_PAGO
    FROM REPORTEDINEXCUBO
    WHERE NEGOCIO = :negocio
      AND TIPO_ENVIO IS NOT NULL
      AND METODO_PAGO IS NOT NULL
    """
    df = run_query(sql, {"negocio": negocio})
    return {
        "envios": sorted(df["TIPO_ENVIO"].dropna().unique().tolist()),
        "pagos": sorted(df["METODO_PAGO"].dropna().unique().tolist()),
    }
