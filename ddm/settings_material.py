"""Settings material preferences and derived widget presentation properties."""

DEFAULTS = {
    'settings_glass_enabled': False,
    'settings_glass_blur': 24,  # Legacy image radius; live compositor blur is system-managed.
    'settings_glass_opacity': 70,
    'settings_no_shadows': False,
    'settings_segment_motion': False,
    'settings_panel_motion': True,
    'settings_card_layout': 'auto',
}

# Flat colours sampled from the user's light/dark BewlyCat recordings.
# Regular and embedded settings roots share this opaque foundation.
BASE_COLORS = {
    False: {'background': '#33373b', 'card': '#3c4044', 'control': '#43444b'},
    True: {'background': '#eeedf4', 'card': '#ffffff', 'control': '#edecef'},
}


def settings_color(role):
    """Opaque settings palette for surfaces outside the settings window."""
    from . import theme
    return BASE_COLORS[theme.is_light()][role]


def base_color(widget, role, fallback):
    window = widget.window()
    if (window.property('settingsGlassWindow') or window.property('settingsGlassContent')
            or widget.property('settingsSolid')):
        return settings_color(role)
    return fallback


def control_stylesheet():
    from .settings_material_paint import control_wash
    rules = []
    for light, colors in BASE_COLORS.items():
        scopes = [f'QWidget[{flag}="true"][appearanceLight="{str(light).lower()}"]'
                  for flag in ('settingsGlassWindow', 'settingsGlassContent')]
        controls = ('QLineEdit', 'QSpinBox', 'QDoubleSpinBox', 'QComboBox', 'QFontComboBox',
                    'QPlainTextEdit', '#StepButton', '#IconButton', 'QPushButton#AppearanceChoice:!checked',
                    'QCheckBox::indicator:!checked')
        selectors = ', '.join(f'{scope} {control}' for scope in scopes for control in controls)
        rules.append(f'{selectors} {{background: {colors["control"]};}}')
        # Explicit zero radius lets the continuous-corner painter own flat list fills too.
        rules.append(', '.join(f'{scope} QAbstractItemView' for scope in scopes)
                     + f' {{background: {colors["card"]}; border-radius: 0px;}}')

        # Target inline fields only. Popup views need an opaque surface of their own.
        glass = f'QWidget[settingsLiveGlass="true"][appearanceLight="{str(light).lower()}"]'
        fields = controls + ('#Search', '#ShortcutEdit', 'QListWidget', 'QListWidget#BlockedUsersList',
                             'QTimeEdit', 'QDateEdit')
        for hover in (False, True):
            color = control_wash(light, hover)
            suffix = ':hover' if hover else ''
            selectors = ', '.join(f'{glass} {field}{suffix}' for field in fields)
            rules.append(f'{selectors} {{background: rgba{color.getRgb()};}}')
        # Native shortcut and spin editors already sit on their parent's fill.
        rules.append(', '.join(f'{glass} {kind} QLineEdit' for kind in ('QKeySequenceEdit', 'QAbstractSpinBox'))
                     + ' {background: transparent;}')
    return '\n'.join(rules)


def normalize(values):
    result = {key: values.get(key, default) for key, default in DEFAULTS.items()}
    for key in ('settings_glass_enabled', 'settings_no_shadows', 'settings_segment_motion', 'settings_panel_motion'):
        if type(result[key]) is not bool:
            result[key] = DEFAULTS[key]
    if result['settings_card_layout'] not in ('auto', 'vertical', 'horizontal'):
        result['settings_card_layout'] = 'auto'
    for key, maximum in (('settings_glass_blur', 40), ('settings_glass_opacity', 100)):
        try:
            result[key] = max(0, min(maximum, int(result[key])))
        except (TypeError, ValueError, OverflowError):
            result[key] = DEFAULTS[key]
    return result


def properties(widget):
    return normalize({key: widget.property(key) for key in DEFAULTS
                      if widget.property(key) is not None})


def segment_motion_enabled(widget):
    scope = widget.parentWidget()
    while scope is not None:
        enabled = scope.property('settings_segment_motion')
        if enabled is not None:
            return enabled is True
        scope = scope.parentWidget()
    return False


def set_segment_motion(widget, enabled):
    enabled = enabled is True
    if widget.property('settings_segment_motion') == enabled:
        return False
    widget.setProperty('settings_segment_motion', enabled)
    from .ui.selection import SegmentMotion
    for control in widget.findChildren(SegmentMotion):
        control.finish()
    from .ui.color_dialog import ColorPalette
    for palette in widget.findChildren(ColorPalette):
        palette.finish_indicator()
    return True


def apply_properties(widget, values):
    from pathlib import Path
    from . import config
    changed = False
    layout_changed = False
    for key, value in normalize(values).items():
        if key == 'settings_segment_motion':
            changed |= set_segment_motion(widget, value)
        elif widget.property(key) != value:
            layout_changed |= key == 'settings_card_layout'
            widget.setProperty(key, value)
            changed = True
    if 'settings_backdrop_path' in values or 'skin_background' in values:
        path = values.get('settings_backdrop_path')
        if path is None:
            path = values.get('skin_background', '')
            path = str(Path(config.data_root()) / path) if path else ''
        if widget.property('settings_backdrop_path') != path:
            widget.setProperty('settings_backdrop_path', path)
            changed = True
    if changed:
        from .settings_layout import SettingsColumns
        if layout_changed:
            for columns in widget.findChildren(SettingsColumns):
                columns._arrange()
        widget.update()
        from PySide6.QtWidgets import QWidget
        for child in widget.findChildren(QWidget):
            child.update()
        from .settings_material_paint import sync_text_contrast
        sync_text_contrast(widget)
    return changed


def shadows_enabled(widget):
    return not bool(widget.window().property('settings_no_shadows'))
