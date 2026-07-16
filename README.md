# Merchant Feed Compliance API

API FastAPI stateless para validar un snapshot tecnico de feeds de Google Merchant Center antes de cargarlos. El comprador previsto son tiendas, agencias performance, PIM, ERP y plataformas de feeds que necesitan detectar errores tecnicos de catalogo sin descargar landing pages, imagenes ni configuracion de cuenta.

Endpoint comercial: `POST /v1/merchant-feed/validate`

- API version: `1.0.0`
- Spec snapshot: `2026-04`
- Rules engine: `merchant-rules-2026-04.1`
- Rules last reviewed: `2026-07-14`
- Python: `3.12`
- Runtime: FastAPI, Starlette, Pydantic 2 y defusedxml con versiones fijadas en `requirements.txt`

## Alcance V1

V1 valida JSON normalizado de esta API, TSV UTF-8/UTF-8-SIG con headers Google y RSS 2.0 XML con namespace `g:`. No descarga URLs, imagenes, schemas, catalogos ni recursos externos durante runtime.

No soporta CSV separado por coma como formato Merchant, crawling, Content API, inventario, feeds suplementarios, validacion editorial, politicas de cuenta, impuestos, shipping account-level real ni certificacion de aprobacion Google. Cuando una conclusion depende de esas partes, el resultado usa `conditional_unverifiable`, `unsupported_features` o un estado no concluyente.

Fuentes usadas para el snapshot y documentacion:

- Google Product data specification: https://support.google.com/merchants/answer/7052112?hl=en
- Google Merchant Center product data specification update 2026: https://support.google.com/merchants/answer/16989427?hl=en
- Google Condition attribute: https://support.google.com/merchants/answer/6324469?hl=en
- Google Shipping attribute: https://support.google.com/merchants/answer/6324484?hl=en
- ISO 4217: https://www.iso.org/iso-4217-currency-codes.html
- Vercel FastAPI: https://vercel.com/docs/frameworks/backend/fastapi
- RapidAPI request headers: https://docs.rapidapi.com/docs/additional-request-headers
- FastAPI testing: https://fastapi.tiangolo.com/tutorial/testing/

## Reglas resumidas

| Grupo | Reglas | Severidad |
| --- | --- | --- |
| Formato/XML | `GMC-FMT-001`, `GMC-XML-001` | high, critical |
| Campos basicos | `GMC-ID-001`, `GMC-TITLE-001`, `GMC-DESC-001`, `GMC-LINK-001`, `GMC-IMG-001` | high |
| Checks offline no concluyentes | `GMC-LINK-002`, `GMC-IMG-002` | info |
| Precio y disponibilidad | `GMC-AVAIL-001`, `GMC-PRICE-001`, `GMC-SALE-001`, `GMC-SALE-002` | high, medium |
| Condition | `GMC-COND-001`, `GMC-COND-003` | high, info |
| UPI/GTIN | `GMC-GTIN-001`, `GMC-UPI-001` a `GMC-UPI-006`, `GMC-IDEX-001`, `GMC-IDEX-002` | high, medium, info |
| Variantes | `GMC-VAR-001`, `GMC-VAR-002` | high, medium |
| Shipping | `GMC-SHIP-001`, `GMC-SHIP-002`, `GMC-SHIP-003` | high, info, medium |
| Limites/desconocidos | `GMC-COUNT-001`, `GMC-UNKNOWN-001` | high, info |

Cada finding contiene `rule_id`, `severity`, `message`, `location`, `evidence` redactada, `recommendation`, `source`, `confidence`, `conclusive` y `finding_type`.

## Request

Content types soportados:

- `application/json`
- `text/tab-separated-values; charset=utf-8`
- `application/xml`
- `text/xml`

JSON acepta `products` o `feed_text`, mas `format`, `target_country`, `content_language`, `spec_version`, `account_shipping_configured`, `default_identifier_profile` y opcionalmente `identifier_profiles_by_item_id`.

Los bodies TSV/XML raw requieren query params `target_country`, `content_language` y `spec_version`; `account_shipping_configured` y `default_identifier_profile` son opcionales. No se aceptan URLs como entrada de feed.

## Response y errores

HTTP 200 significa que el request cumplio el contrato y el analisis termino, aunque el feed sea invalido. La respuesta incluye:

`valid`, `profile`, `spec_version`, `products_total`, `valid_products`, `object_count`, `errors_by_rule`, `items`, `conditional_checks`, `unknown_attributes`, `warnings`, `unsupported_features`, `limitations`, `rules_version`, `rules_last_reviewed`, `truncated` y `meta`.

Errores HTTP con envelope:

- `403 FORBIDDEN`: secreto RapidAPI ausente o incorrecto cuando `RAPIDAPI_PROXY_SECRET` existe.
- `413 PAYLOAD_TOO_LARGE` o `LIMIT_EXCEEDED`: bytes, profundidad, filas, columnas u objetos superan el limite.
- `415 UNSUPPORTED_MEDIA_TYPE`: `Content-Type` no soportado.
- `422 INVALID_INPUT`: envelope, query params o tipos del request invalidos.
- `503 PROCESSING_LIMIT_EXCEEDED`: `DeadlineBudget` o salida minima excedida.
- `500 INTERNAL_ERROR`: fallo inesperado sanitizado.

V1 no implementa `429`, `502`, `504` ni `X-RapidAPI-Billing`.

## Limites

- Entrada maxima: 3.0 MB.
- Productos: 2,000.
- Columnas/atributos por item: 150.
- Detalle de items: hasta 500.
- Findings detallados: hasta 1,000.
- Salida maxima: 1.0 MB.
- JSON/XML profundidad: 100.
- Deadline local: 12 segundos, con check cada 50 productos.

Si el detalle supera el limite de salida, se trunca de forma determinista preservando resumen, conteos, `truncated`, warnings y limitations. Si ni el resumen cabe, se devuelve `503 PROCESSING_LIMIT_EXCEEDED`.

## Privacidad y logging

La API no persiste requests, feeds, resultados ni identificadores. Los logs JSON incluyen solo `request_id`, ruta, metodo, status, `processing_ms`, bytes aproximados, conteos agregados y codigos de reglas. No se registran cuerpos, IDs, titulos, descripciones, URLs completas ni headers sensibles.

Headers sensibles redactados por politica defensiva: `X-RapidAPI-Key`, `X-RapidAPI-Proxy-Secret`, `X-RapidAPI-User`, `X-RapidAPI-Subscription`, `Authorization`, `Cookie` y `Set-Cookie`.

En findings, la evidencia usa indice de item y hash corto del ID. El ID puede volver al caller dentro de `items[].id`, porque forma parte de su propia respuesta.

## Artefactos versionados

Los catalogos locales viven en `service/data/`:

- `identifier_profiles.json`
- `shipping_countries_2026_04.json`
- `iso4217.json`
- `attribute_catalog_2026_04.json`
- `MANIFEST.json`

`MANIFEST.json` registra `artifact_id`, `local_path`, `source_url`, `source_version`, `source_tag_or_commit`, `source_date`, `retrieved_at`, `license` y `sha256`. Los tests recalculan cada hash. Para actualizar un catalogo: editar el JSON desde una fuente oficial fijada, recalcular SHA-256 sobre bytes finales, actualizar `MANIFEST.json` y ejecutar `python -m pytest -q`. No hay descargas runtime.

## Variables de entorno

- `RAPIDAPI_PROXY_SECRET`: opcional. Si esta vacia o ausente, `/v1/*` permite llamadas directas para desarrollo local. Si existe, toda ruta `/v1/*` exige `X-RapidAPI-Proxy-Secret` y compara con `hmac.compare_digest`.

Los endpoints `GET /`, `GET /health`, `GET /docs` y `GET /openapi.json` permanecen publicos aunque exista el secreto.

## Ejecucion local

```bash
python -m pip install -r requirements.txt
python -c "from app import app; print(app.version)"
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Para servir localmente, use un runner ASGI instalado fuera del runtime empaquetado, por ejemplo:

```bash
python -m uvicorn app:app --reload
```

## Ejemplos curl

Llamada directa JSON:

```bash
curl -X POST "http://localhost:8000/v1/merchant-feed/validate" \
  -H "Content-Type: application/json" \
  -d '{
    "products": [{
      "id": "SKU-1",
      "title": "Blue shirt",
      "description": "Cotton shirt",
      "link": "https://shop.example/p/1",
      "image_link": "https://shop.example/i/1",
      "availability": "in_stock",
      "price": "29.90 USD",
      "condition": "new",
      "brand": "Example",
      "gtin": "00012345600012"
    }],
    "format": "json",
    "target_country": "US",
    "content_language": "en",
    "spec_version": "2026-04",
    "account_shipping_configured": true,
    "default_identifier_profile": "general_with_gtin"
  }'
```

Raw TSV:

```bash
curl -X POST "http://localhost:8000/v1/merchant-feed/validate?target_country=US&content_language=en&spec_version=2026-04&account_shipping_configured=true&default_identifier_profile=general_with_gtin" \
  -H "Content-Type: text/tab-separated-values; charset=utf-8" \
  --data-binary $'id\ttitle\tdescription\tlink\timage_link\tavailability\tprice\tcondition\tbrand\tgtin\nSKU-1\tBlue shirt\tCotton shirt\thttps://shop.example/p/1\thttps://shop.example/i/1\tin_stock\t29.90 USD\tnew\tExample\t00012345600012\n'
```

Via RapidAPI proxy:

```bash
curl -X POST "https://YOUR-RAPIDAPI-HOST/v1/merchant-feed/validate" \
  -H "Content-Type: application/json" \
  -H "X-RapidAPI-Proxy-Secret: $RAPIDAPI_PROXY_SECRET" \
  -d '{"products":[],"format":"json","target_country":"US","content_language":"en","spec_version":"2026-04"}'
```

## Vercel y GitHub

La aplicacion ASGI se exporta como `app` desde `app.py`, que es un entrypoint soportado por Vercel para FastAPI. Para publicar cuando corresponda:

1. Crear el repositorio GitHub `merchant-feed-compliance` y subir el codigo.
2. Importar el repo en Vercel.
3. Configurar Python 3.12 y variables de entorno como `RAPIDAPI_PROXY_SECRET`.
4. Ejecutar localmente `python -m pytest -q`.
5. Ejecutar `vercel deploy` desde la CLI si el propietario aprueba el deploy.

Este proyecto no ejecuta deploy ni publica en RapidAPI por si mismo.

## Limitaciones reales

La API detecta errores tecnicos y casos no concluyentes del snapshot V1. No sustituye Merchant Center, no garantiza aprobacion, no certifica politicas, no verifica cuenta, dominio, landing page, imagen, impuestos, disponibilidad real ni shipping real. Las conclusiones offline favorables solo significan que no se encontro una violacion concluyente dentro del alcance implementado.
