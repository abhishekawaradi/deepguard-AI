from pathlib import Path

path = Path("backend/app/main.py")
text = path.read_text(encoding="utf-8")

import_line = "from backend.app.api.apk import router as apk_router"

if import_line not in text:
    text = text.replace(
        "from backend.app.api.fusion import router as fusion_router",
        "from backend.app.api.fusion import router as fusion_router\n"
        + import_line,
    )

router_line = "app.include_router(apk_router)"

if router_line not in text:
    text = text.replace(
        "app.include_router(fusion_router)",
        "app.include_router(fusion_router)\n"
        + router_line,
    )

path.write_text(text, encoding="utf-8")

print("APK router registration completed.")
