"""AppKit compositor material behind the transparent Qt window surface."""
import logging


def blur_available():
    from importlib.util import find_spec
    return find_spec('AppKit') is not None and find_spec('objc') is not None


def _view(widget):
    import objc
    return objc.objc_object(c_void_p=int(widget.winId()))


_effect_type = None


def _new_effect(view):
    global _effect_type
    import AppKit
    if _effect_type is None:
        class DDMBackdropView(AppKit.NSVisualEffectView):
            def hitTest_(self, point):
                return None  # Keep mouse input in the Qt controls above the material.
        _effect_type = DDMBackdropView
    effect = _effect_type.alloc().initWithFrame_(view.bounds())
    effect.setAutoresizingMask_(AppKit.NSViewWidthSizable | AppKit.NSViewHeightSizable)
    effect.setMaterial_(AppKit.NSVisualEffectMaterialUnderWindowBackground)
    effect.setBlendingMode_(AppKit.NSVisualEffectBlendingModeBehindWindow)
    effect.setState_(AppKit.NSVisualEffectStateActive)
    return effect


def apply_blur(widget, enabled):
    if not blur_available():
        return False
    try:
        import AppKit
        effect = getattr(widget, '_mac_blur_view', None)
        if not enabled:
            if effect is not None:
                effect.removeFromSuperview()
                widget._mac_blur_view = None
            return False
        view = _view(widget)
        if effect is None:
            effect = widget._mac_blur_view = _new_effect(view)
        effect.setFrame_(view.bounds())
        if effect.superview() != view:
            effect.removeFromSuperview()
            view.addSubview_positioned_relativeTo_(effect, AppKit.NSWindowBelow, None)
        window = view.window()
        if window is not None:
            window.setOpaque_(False)
            window.setBackgroundColor_(AppKit.NSColor.clearColor())
        return True
    except (ImportError, AttributeError, ValueError, RuntimeError):
        logging.getLogger(__name__).exception('macOS 窗口材质不可用')
        return False


def set_window_corners(widget, enabled):
    try:
        from .. import theme
        view = _view(widget)
        view.setWantsLayer_(True)
        view.layer().setCornerRadius_(theme.RADIUS_MD if enabled else 0)
        view.layer().setMasksToBounds_(bool(enabled))
        return bool(enabled)
    except (ImportError, AttributeError, ValueError, RuntimeError):
        return False


def apply_frame(widget, light):
    if not blur_available():
        return False
    import AppKit
    view = _view(widget)
    view.setAppearance_(AppKit.NSAppearance.appearanceNamed_(
        AppKit.NSAppearanceNameAqua if light else AppKit.NSAppearanceNameDarkAqua))
    return set_window_corners(widget, True)
