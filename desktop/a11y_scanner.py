import logging
import platform

logger = logging.getLogger(__name__)

_INTERACTIVE_WINDOWS_CONTROLS = {
    "ButtonControl",
    "EditControl",
    "HyperlinkControl",
    "MenuItemControl",
    "ListItemControl",
    "TabItemControl",
    "ComboBoxControl",
}

_INTERACTIVE_MAC_ROLES = {
    "AXButton",
    "AXCheckBox",
    "AXComboBox",
    "AXLink",
    "AXMenuButton",
    "AXMenuItem",
    "AXPopUpButton",
    "AXRadioButton",
    "AXTextArea",
    "AXTextField",
}


def _windows_elements(max_elements: int) -> list[dict]:
    try:
        import uiautomation as auto
    except ImportError:
        logger.warning("Windows accessibility scanning requires the uiautomation package.")
        return []

    elements = []
    try:
        window = auto.GetForegroundControl()
        if not window:
            return []
        for control, _depth in auto.WalkControl(window):
            if len(elements) >= max_elements:
                break
            control_type = control.ControlTypeName
            if control_type not in _INTERACTIVE_WINDOWS_CONTROLS:
                continue

            name = (control.Name or "").strip()
            rect = control.BoundingRectangle
            left = int(rect.left)
            top = int(rect.top)
            right = int(rect.right)
            bottom = int(rect.bottom)
            if not name or right <= left or bottom <= top:
                continue

            elements.append({
                "id": len(elements),
                "type": control_type.removesuffix("Control"),
                "text": name[:80],
                "x": (left + right) // 2,
                "y": (top + bottom) // 2,
            })
    except Exception:
        logger.warning("Windows accessibility scan failed; falling back to screenshot planning.", exc_info=True)
        return []

    return elements


def _mac_attribute(ax, element, name):
    error, value = ax.AXUIElementCopyAttributeValue(element, name, None)
    if error != 0:
        return None
    return value


def _mac_frame(ax, element):
    from Quartz import AXValueGetValue, kAXValueCGPointType, kAXValueCGSizeType

    position = _mac_attribute(ax, element, "AXPosition")
    size = _mac_attribute(ax, element, "AXSize")
    if position is None or size is None:
        return None
    has_position, point = AXValueGetValue(position, kAXValueCGPointType, None)
    has_size, dimensions = AXValueGetValue(size, kAXValueCGSizeType, None)
    if not has_position or not has_size or dimensions.width <= 0 or dimensions.height <= 0:
        return None
    return (
        int(point.x),
        int(point.y),
        int(point.x + dimensions.width),
        int(point.y + dimensions.height),
    )


def _mac_elements(max_elements: int) -> list[dict]:
    try:
        from AppKit import NSWorkspace
        import ApplicationServices as ax
    except ImportError:
        logger.warning("macOS accessibility scanning requires pyobjc-framework-ApplicationServices.")
        return []

    try:
        application = NSWorkspace.sharedWorkspace().frontmostApplication()
        if application is None:
            return []
        app_element = ax.AXUIElementCreateApplication(application.processIdentifier())
        window = _mac_attribute(ax, app_element, "AXFocusedWindow")
        if window is None:
            return []

        elements = []
        pending = [(window, 0)]
        while pending and len(elements) < max_elements:
            element, depth = pending.pop()
            role = _mac_attribute(ax, element, "AXRole")
            if role in _INTERACTIVE_MAC_ROLES:
                name = (
                    _mac_attribute(ax, element, "AXTitle")
                    or _mac_attribute(ax, element, "AXDescription")
                    or ""
                )
                frame = _mac_frame(ax, element)
                if name and frame:
                    left, top, right, bottom = frame
                    elements.append({
                        "id": len(elements),
                        "type": str(role).removeprefix("AX"),
                        "text": str(name).strip()[:80],
                        "x": (left + right) // 2,
                        "y": (top + bottom) // 2,
                    })

            if depth >= 8:
                continue
            children = _mac_attribute(ax, element, "AXChildren") or []
            pending.extend((child, depth + 1) for child in reversed(children))
    except Exception:
        logger.warning("macOS accessibility scan failed; falling back to screenshot planning.", exc_info=True)
        return []


def extract_active_window_ui(max_elements: int = 80) -> list[dict]:
    """Return interactive controls in the foreground window, if supported."""
    if max_elements < 1:
        return []

    system = platform.system()
    if system == "Windows":
        return _windows_elements(max_elements)
    if system == "Darwin":
        return _mac_elements(max_elements)
    return []
