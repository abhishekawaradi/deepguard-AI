from __future__ import annotations

from typing import Any

from androguard.core.apk import APK


def _safe_list(value: Any) -> list[str]:
    if value is None:
        return []

    try:
        return sorted({str(item) for item in value})
    except Exception:
        return []


def _component_info(
    apk: APK,
    getter_name: str,
) -> list[dict[str, Any]]:
    getter = getattr(apk, getter_name, None)

    if getter is None:
        return []

    try:
        values = getter()
    except Exception:
        return []

    components: list[dict[str, Any]] = []

    for component in values or []:
        name = str(component)

        components.append(
            {
                "name": name,
            }
        )

    return components


def _exported_components(
    apk: APK,
    component_getter: str,
) -> list[str]:
    getter = getattr(apk, component_getter, None)

    if getter is None:
        return []

    try:
        components = getter()
    except Exception:
        return []

    exported: list[str] = []

    for component in components or []:
        try:
            if apk.get_exported(component):
                exported.append(str(component))
        except Exception:
            continue

    return sorted(set(exported))


def analyze_manifest(apk: APK) -> dict[str, Any]:
    """
    Extract static AndroidManifest-related information.

    No APK code is executed.
    """

    activities = _component_info(apk, "get_activities")
    services = _component_info(apk, "get_services")
    receivers = _component_info(apk, "get_receivers")
    providers = _component_info(apk, "get_providers")

    activity_names = [item["name"] for item in activities]
    service_names = [item["name"] for item in services]
    receiver_names = [item["name"] for item in receivers]
    provider_names = [item["name"] for item in providers]

    exported_activities = _exported_components(
        apk,
        "get_activities",
    )

    exported_services = _exported_components(
        apk,
        "get_services",
    )

    exported_receivers = _exported_components(
        apk,
        "get_receivers",
    )

    exported_providers = _exported_components(
        apk,
        "get_providers",
    )

    try:
        main_activities = _safe_list(
            apk.get_main_activities()
        )
    except Exception:
        main_activities = []

    try:
        uses_features = _safe_list(
            apk.get_features()
        )
    except Exception:
        uses_features = []

    try:
        libraries = _safe_list(
            apk.get_libraries()
        )
    except Exception:
        libraries = []

    try:
        permissions = _safe_list(
            apk.get_permissions()
        )
    except Exception:
        permissions = []

    try:
        declared_permissions = _safe_list(
            apk.get_declared_permissions()
        )
    except Exception:
        declared_permissions = []

    return {
        "package_name": apk.get_package(),
        "app_name": apk.get_app_name(),
        "version_name": apk.get_androidversion_name(),
        "version_code": apk.get_androidversion_code(),
        "min_sdk": apk.get_min_sdk_version(),
        "target_sdk": apk.get_target_sdk_version(),

        "main_activities": main_activities,

        "activities": activity_names,
        "services": service_names,
        "receivers": receiver_names,
        "providers": provider_names,

        "exported_activities": exported_activities,
        "exported_services": exported_services,
        "exported_receivers": exported_receivers,
        "exported_providers": exported_providers,

        "component_counts": {
            "activities": len(activity_names),
            "services": len(service_names),
            "receivers": len(receiver_names),
            "providers": len(provider_names),
        },

        "permissions": permissions,
        "declared_permissions": declared_permissions,
        "uses_features": uses_features,
        "libraries": libraries,
    }
