import html
import re
from urllib.parse import quote
import math
import streamlit as st
from i18n import get_lang, get_theme, t, t_fmt

ENTERPRISE_PALETTE = {
    "bg_canvas": "#F3F5F8",
    "bg_card": "#FFFFFF",
    "bg_subtle": "#F8FAFC",
    "bg_readonly": "#F1F5F9",
    "border_subtle": "#DCE2EA",
    "border_hover": "#CBD5E1",
    "navy_primary": "#183B63",
    "navy_hover": "#122D4C",
    "text_primary": "#1E293B",
    "text_muted": "#64748B",
    "amber_accent": "#B45309",
    "amber_bg": "#FFFBEB",
    "amber_border": "#FDE68A",
    "amber_title": "#92400E",
    "amber_text": "#78350F",
    "danger_accent": "#B91C1C",
    "danger_bg": "#FEF2F2",
    "danger_border": "#FECACA",
    "danger_title": "#991B1B",
    "danger_text": "#7F1D1D",
    "info_accent": "#183B63",
    "info_bg": "#F8FAFC",
    "info_border": "#CBD5E1",
    "info_title": "#183B63",
    "info_text": "#334155",
    "success_accent": "#15803D",
    "success_bg": "#F0FDF4",
    "success_border": "#BBF7D0",
    "success_title": "#166534",
    "success_text": "#14532D",
}


def _esc(val) -> str:
    if val is None:
        return ""
    return html.escape(str(val), quote=True)


def _get_tokens(theme: str | None = None, lang: str | None = None) -> dict[str, str]:
    th = (theme or get_theme()).lower()
    lg = (lang or get_lang()).lower()
    is_dark = th == "dark"
    is_ltr = lg == "en"
    if is_dark:
        return {
            "theme": "dark",
            "dir": "ltr" if is_ltr else "rtl",
            "align": "left" if is_ltr else "right",
            "accent_side": "border-left" if is_ltr else "border-right",
            "accent_w_side": "border-left-width" if is_ltr else "border-right-width",
            "cell_div_side": "border-right" if is_ltr else "border-left",
            "bg_canvas": "#0B1120",
            "bg_card": "#111827",
            "bg_subtle": "#1E293B",
            "bg_readonly": "#0F172A",
            "bg_header": "rgba(11, 17, 32, 0.94)",
            "border": "#334155",
            "border_soft": "#1E293B",
            "border_hover": "#475569",
            "primary": "#2563EB",
            "primary_hover": "#1D4ED8",
            "shield_bg": "#1E3A8A",
            "text_strong": "#F8FAFC",
            "text_primary": "#E2E8F0",
            "text_secondary": "#CBD5E1",
            "text_muted": "#94A3B8",
            "text_label": "#CBD5E1",
            "pill_bg": "rgba(37, 99, 235, 0.16)",
            "pill_bd": "#3B82F6",
            "pill_fg": "#93C5FD",
            "hover_row": "#1E293B",
            "zebra_row": "#0F172A",
            "thead_bg": "#1E293B",
            "nc_row_bg": "rgba(185, 28, 28, 0.18)",
            "nc_row_hover": "rgba(185, 28, 28, 0.28)",
            "nc_row_fg": "#FCA5A5",
            "shadow": "0 2px 6px rgba(0, 0, 0, 0.35)",
            "popover_shadow": "0 10px 28px rgba(0, 0, 0, 0.55)",
            "code_bg": "#1E293B",
            "code_fg": "#93C5FD",
        }
    return {
        "theme": "light",
        "dir": "ltr" if is_ltr else "rtl",
        "align": "left" if is_ltr else "right",
        "accent_side": "border-left" if is_ltr else "border-right",
        "accent_w_side": "border-left-width" if is_ltr else "border-right-width",
        "cell_div_side": "border-right" if is_ltr else "border-left",
        "bg_canvas": "#F3F5F8",
        "bg_card": "#FFFFFF",
        "bg_subtle": "#F8FAFC",
        "bg_readonly": "#F1F5F9",
        "bg_header": "rgba(243, 245, 248, 0.94)",
        "border": "#DCE2EA",
        "border_soft": "#EEF2F6",
        "border_hover": "#CBD5E1",
        "primary": "#183B63",
        "primary_hover": "#122D4C",
        "shield_bg": "#183B63",
        "text_strong": "#0F172A",
        "text_primary": "#1E293B",
        "text_secondary": "#334155",
        "text_muted": "#64748B",
        "text_label": "#475569",
        "pill_bg": "#EFF6FF",
        "pill_bd": "#BFDBFE",
        "pill_fg": "#183B63",
        "hover_row": "#F1F5F9",
        "zebra_row": "#FAFBFD",
        "thead_bg": "#183B63",
        "nc_row_bg": "#FEF2F2",
        "nc_row_hover": "#FEE2E2",
        "nc_row_fg": "#7F1D1D",
        "shadow": "0 1px 2px rgba(15, 23, 42, 0.03)",
        "popover_shadow": "0 8px 24px rgba(15, 23, 42, 0.1)",
        "code_bg": "#F1F5F9",
        "code_fg": "#183B63",
    }


def get_global_light_enterprise_css(
    local_font_css: str = "",
    theme: str | None = None,
    lang: str | None = None,
) -> str:
    """قواعد التنسيق المؤسسي الموحد (يدعم الوضع المضيء/المظلم والعربية/الإنجليزية على مستوى التطبيق)."""
    T = _get_tokens(theme=theme, lang=lang)
    return f"""<style>
{local_font_css}

:root, .stApp, [data-testid="stAppViewContainer"] {{
    --primary-color: {T['primary']} !important;
    --background-color: {T['bg_canvas']} !important;
    --secondary-background-color: {T['bg_card']} !important;
    --text-color: {T['text_primary']} !important;
    --font: 'IBM Plex Sans Arabic', 'Inter', 'Noto Sans Arabic', 'Segoe UI', Tahoma, sans-serif !important;
}}

html, body, .stApp, p, h1, h2, h3, h4, h5, h6, label, input, textarea, select, button, li, td, th {{
    font-family: 'IBM Plex Sans Arabic', 'Inter', 'Noto Sans Arabic', 'Segoe UI', Tahoma, sans-serif !important;
    font-variant-numeric: tabular-nums;
}}

[data-testid="stIconMaterial"],
.material-symbols-rounded,
.material-symbols-outlined,
.material-icons,
span[translate="no"] {{
    font-family: 'Material Symbols Rounded', 'Material Symbols Outlined', 'Material Icons' !important;
    font-feature-settings: 'liga' 1 !important;
    direction: ltr !important;
}}

.stApp {{
    background-color: {T['bg_canvas']} !important;
    background-image: none !important;
    color: {T['text_primary']} !important;
}}

section[data-testid="stMain"] .block-container,
[data-testid="stMainBlockContainer"] {{
    direction: {T['dir']} !important;
    text-align: {T['align']} !important;
    padding-top: 3.4rem !important;
    padding-bottom: 2.2rem !important;
    max-width: 1480px !important;
}}

div[data-testid="stArrowVegaLiteChart"],
div[data-testid="stVegaLiteChart"],
.vega-embed, .vega-embed svg, .vega-embed canvas {{
    direction: ltr !important;
    text-align: left !important;
}}

header[data-testid="stHeader"] {{
    background: {T['bg_header']} !important;
    backdrop-filter: blur(8px);
    border-bottom: 1px solid {T['border']};
}}

[data-testid="stToolbar"],
.stAppDeployButton,
#MainMenu,
footer {{
    visibility: hidden !important;
    display: none !important;
}}

h1, h2, h3, h4, .mk-title, .mk-subtitle, .mk-eyebrow, .ent-header-title, .ent-page-title, .app-hdr-title, .app-hdr-sub {{
    caret-color: transparent !important;
}}

/* بطاقة الترويسة الرئيسية الموحدة */
div.st-key-app_main_header_card {{
    background: {T['bg_card']} !important;
    border: 1px solid {T['border']} !important;
    border-radius: 10px !important;
    padding: 14px 20px !important;
    margin-bottom: 12px !important;
    box-shadow: {T['shadow']} !important;
}}
div.st-key-app_main_header_card > div[data-testid="stVerticalBlockBorderWrapper"] {{
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    padding: 0 !important;
}}
.app-hdr-brand {{
    display: flex !important;
    align-items: center !important;
    justify-content: flex-start !important;
    gap: 14px !important;
    width: 100% !important;
    direction: {T['dir']} !important;
    text-align: {T['align']} !important;
}}
.app-hdr-text {{
    min-width: 0 !important;
    flex: 1 1 auto !important;
    direction: {T['dir']} !important;
    text-align: {T['align']} !important;
}}
.app-hdr-shield {{
    width: 46px;
    height: 46px;
    border-radius: 10px;
    background: {T['shield_bg']};
    color: #FFFFFF;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    box-shadow: 0 2px 6px rgba(24, 59, 99, 0.22);
}}
.app-hdr-title {{
    margin: 0 !important;
    font-size: 20px !important;
    font-weight: 700 !important;
    color: {T['text_strong']} !important;
    line-height: 1.35 !important;
    text-align: {T['align']} !important;
}}
.app-hdr-sub {{
    margin: 2px 0 0 0 !important;
    font-size: 12.5px !important;
    color: {T['text_muted']} !important;
    font-weight: 500 !important;
    text-align: {T['align']} !important;
}}
div[data-testid="stIFrame"],
iframe {{
    border: none !important;
    background: transparent !important;
}}
div.st-key-global_lang_toggle button,
div.st-key-global_theme_toggle button {{
    background: {T['bg_subtle']} !important;
    border: 1px solid {T['border']} !important;
    color: {T['text_primary']} !important;
    border-radius: 8px !important;
    min-height: 38px !important;
    font-size: 13px !important;
    font-weight: 600 !important;
    padding: 6px 12px !important;
}}
div.st-key-global_lang_toggle button p,
div.st-key-global_theme_toggle button p {{
    color: {T['text_primary']} !important;
    -webkit-text-fill-color: {T['text_primary']} !important;
}}
div.st-key-global_lang_toggle button:hover,
div.st-key-global_theme_toggle button:hover {{
    border-color: {T['primary']} !important;
    background: {T['hover_row']} !important;
}}

/* الترويسة المؤسسية العلوية */
.mk-topbar {{
    background: {T['bg_card']};
    border: 1px solid {T['border']};
    border-radius: 10px;
    padding: 16px 22px;
    margin-bottom: 12px;
    box-shadow: {T['shadow']};
}}
.mk-topbar-head {{ display: flex; flex-direction: column; gap: 2px; }}
.mk-topbar-meta {{
    margin-top: 12px; padding-top: 11px; border-top: 1px solid {T['border_soft']};
    display: flex; align-items: center; justify-content: flex-start; gap: 8px; flex-wrap: wrap;
}}
.mk-eyebrow {{
    font-family: 'Inter', sans-serif !important;
    font-size: 11px; font-weight: 700; letter-spacing: 0.7px;
    color: {T['primary']}; text-transform: uppercase; margin-bottom: 2px;
}}
.mk-title {{ margin: 0; font-size: 20px !important; font-weight: 700 !important; color: {T['text_strong']} !important; line-height: 1.4 !important; }}
.mk-meta-pills {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
.mk-pill {{
    background: {T['bg_card']}; border: 1px solid {T['border']}; color: {T['text_secondary']};
    padding: 5px 12px; border-radius: 7px; font-size: 12.5px; font-weight: 600; white-space: nowrap;
    display: inline-flex; align-items: center; gap: 6px;
}}
.mk-pill-active {{
    background: {T['pill_bg']}; border-color: {T['pill_bd']}; color: {T['pill_fg']};
}}

/* شريط التنقل الرئيسي وشبكة اختيار النماذج (عرض 100% + إخفاء دوائر الراديو بالكامل) */
div.st-key-main_nav_bar,
div.st-key-main_nav_bar > div,
div.st-key-main_nav_bar div[data-testid="stRadio"],
div.st-key-main_nav_bar div[data-testid="stRadio"] > div,
div.st-key-rep_form_radio,
div.st-key-rep_form_radio > div,
div.st-key-rep_form_radio div[data-testid="stRadio"],
div.st-key-rep_form_radio div[data-testid="stRadio"] > div {{
    width: 100% !important;
    max-width: 100% !important;
    align-self: stretch !important;
}}
div.st-key-main_nav_bar div[data-testid="stRadioGroup"],
div.st-key-main_nav_bar div[role="radiogroup"] {{
    display: grid !important;
    grid-template-columns: repeat(4, minmax(0, 1fr)) !important;
    width: 100% !important;
    max-width: 100% !important;
    gap: 8px !important;
    direction: {T['dir']} !important;
    background: {T['bg_card']} !important;
    padding: 9px !important;
    border-radius: 10px !important;
    border: 1px solid {T['border']} !important;
    box-shadow: {T['shadow']} !important;
    margin-bottom: 14px !important;
}}
div.st-key-rep_form_radio div[data-testid="stRadioGroup"],
div.st-key-rep_form_radio div[role="radiogroup"] {{
    display: grid !important;
    grid-template-columns: repeat(3, minmax(0, 1fr)) !important;
    width: 100% !important;
    max-width: 100% !important;
    gap: 8px !important;
    direction: {T['dir']} !important;
    background: {T['bg_card']} !important;
    padding: 9px !important;
    border-radius: 10px !important;
    border: 1px solid {T['border']} !important;
    box-shadow: {T['shadow']} !important;
    margin-bottom: 12px !important;
}}
@media (max-width: 900px) {{
    div.st-key-main_nav_bar div[data-testid="stRadioGroup"],
    div.st-key-main_nav_bar div[role="radiogroup"],
    div.st-key-rep_form_radio div[data-testid="stRadioGroup"],
    div.st-key-rep_form_radio div[role="radiogroup"] {{
        grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
    }}
}}
@media (max-width: 520px) {{
    div.st-key-main_nav_bar div[data-testid="stRadioGroup"],
    div.st-key-main_nav_bar div[role="radiogroup"],
    div.st-key-rep_form_radio div[data-testid="stRadioGroup"],
    div.st-key-rep_form_radio div[role="radiogroup"] {{
        grid-template-columns: 1fr !important;
    }}
}}
div.st-key-main_nav_bar div[data-testid="stRadioGroup"] > div,
div.st-key-rep_form_radio div[data-testid="stRadioGroup"] > div {{
    width: 100% !important;
    min-width: 0 !important;
}}
div.st-key-main_nav_bar label[data-testid="stRadioOption"],
div.st-key-main_nav_bar div[role="radiogroup"] > label,
div.st-key-rep_form_radio label[data-testid="stRadioOption"],
div.st-key-rep_form_radio div[role="radiogroup"] > label {{
    width: 100% !important;
    display: flex !important;
    justify-content: center !important;
    align-items: center !important;
    background: {T['bg_card']} !important;
    border: 1px solid {T['border']} !important;
    border-radius: 8px !important;
    padding: 8px 10px !important;
    min-height: 44px !important;
    margin: 0 !important;
    cursor: pointer !important;
    transition: all 0.15s ease !important;
}}
div.st-key-rep_form_radio label[data-testid="stRadioOption"],
div.st-key-rep_form_radio div[role="radiogroup"] > label {{
    background: {T['bg_subtle']} !important;
    min-height: 48px !important;
}}
div.st-key-main_nav_bar label[data-testid="stRadioOption"] > div,
div.st-key-rep_form_radio label[data-testid="stRadioOption"] > div {{
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
    width: 100% !important;
    gap: 0 !important;
}}
div.st-key-main_nav_bar label[data-testid="stRadioOption"] input[type="radio"],
div.st-key-main_nav_bar div[role="radiogroup"] > label input[type="radio"],
div.st-key-main_nav_bar label[data-testid="stRadioOption"] > div > div:not(:has(p)):not(:has([data-testid="stMarkdownContainer"])),
div.st-key-main_nav_bar label[data-testid="stRadioOption"] > div:not(:has(p)):not([data-testid="stMarkdownContainer"]):not(:has([data-testid="stMarkdownContainer"])),
div.st-key-main_nav_bar div[role="radiogroup"] > label > div > div:not(:has(p)):not(:has([data-testid="stMarkdownContainer"])),
div.st-key-rep_form_radio label[data-testid="stRadioOption"] input[type="radio"],
div.st-key-rep_form_radio div[role="radiogroup"] > label input[type="radio"],
div.st-key-rep_form_radio label[data-testid="stRadioOption"] > div > div:not(:has(p)):not(:has([data-testid="stMarkdownContainer"])),
div.st-key-rep_form_radio label[data-testid="stRadioOption"] > div:not(:has(p)):not([data-testid="stMarkdownContainer"]):not(:has([data-testid="stMarkdownContainer"])),
div.st-key-rep_form_radio div[role="radiogroup"] > label > div > div:not(:has(p)):not(:has([data-testid="stMarkdownContainer"])) {{
    display: none !important;
    width: 0 !important;
    height: 0 !important;
    min-width: 0 !important;
    margin: 0 !important;
    padding: 0 !important;
    opacity: 0 !important;
    overflow: hidden !important;
}}
div.st-key-main_nav_bar label[data-testid="stRadioOption"] p,
div.st-key-main_nav_bar label[data-testid="stRadioOption"] span,
div.st-key-main_nav_bar div[role="radiogroup"] > label p,
div.st-key-main_nav_bar div[role="radiogroup"] > label span,
div.st-key-rep_form_radio label[data-testid="stRadioOption"] p,
div.st-key-rep_form_radio label[data-testid="stRadioOption"] span,
div.st-key-rep_form_radio div[role="radiogroup"] > label p,
div.st-key-rep_form_radio div[role="radiogroup"] > label span {{
    color: {T['text_secondary']} !important;
    -webkit-text-fill-color: {T['text_secondary']} !important;
    font-size: 13px !important;
    font-weight: 600 !important;
    margin: 0 !important;
    text-align: center !important;
    display: inline-flex !important;
    align-items: center !important;
    justify-content: center !important;
    gap: 7px !important;
}}
div.st-key-main_nav_bar label[data-testid="stRadioOption"]:hover,
div.st-key-main_nav_bar div[role="radiogroup"] > label:hover,
div.st-key-rep_form_radio label[data-testid="stRadioOption"]:hover,
div.st-key-rep_form_radio div[role="radiogroup"] > label:hover {{
    background: {T['bg_subtle']} !important;
    border-color: {T['primary']} !important;
}}
div.st-key-main_nav_bar label[data-testid="stRadioOption"]:hover p,
div.st-key-main_nav_bar label[data-testid="stRadioOption"]:hover span,
div.st-key-main_nav_bar div[role="radiogroup"] > label:hover p,
div.st-key-main_nav_bar div[role="radiogroup"] > label:hover span,
div.st-key-rep_form_radio label[data-testid="stRadioOption"]:hover p,
div.st-key-rep_form_radio label[data-testid="stRadioOption"]:hover span,
div.st-key-rep_form_radio div[role="radiogroup"] > label:hover p,
div.st-key-rep_form_radio div[role="radiogroup"] > label:hover span {{
    color: {T['primary']} !important;
    -webkit-text-fill-color: {T['primary']} !important;
}}
div.st-key-main_nav_bar label[data-testid="stRadioOption"][data-selected="true"],
div.st-key-main_nav_bar div[role="radiogroup"] > div[data-selected="true"] > label,
div.st-key-main_nav_bar div[role="radiogroup"] > label:has(input:checked),
div.st-key-rep_form_radio label[data-testid="stRadioOption"][data-selected="true"],
div.st-key-rep_form_radio div[role="radiogroup"] > div[data-selected="true"] > label,
div.st-key-rep_form_radio div[role="radiogroup"] > label:has(input:checked) {{
    background: {T['primary']} !important;
    border: 1px solid {T['primary']} !important;
    box-shadow: 0 1px 3px rgba(24, 59, 99, 0.25) !important;
}}
div.st-key-main_nav_bar label[data-testid="stRadioOption"][data-selected="true"] p,
div.st-key-main_nav_bar label[data-testid="stRadioOption"][data-selected="true"] span,
div.st-key-main_nav_bar div[role="radiogroup"] > div[data-selected="true"] > label p,
div.st-key-main_nav_bar div[role="radiogroup"] > div[data-selected="true"] > label span,
div.st-key-main_nav_bar div[role="radiogroup"] > label:has(input:checked) p,
div.st-key-main_nav_bar div[role="radiogroup"] > label:has(input:checked) span,
div.st-key-rep_form_radio label[data-testid="stRadioOption"][data-selected="true"] p,
div.st-key-rep_form_radio label[data-testid="stRadioOption"][data-selected="true"] span,
div.st-key-rep_form_radio div[role="radiogroup"] > div[data-selected="true"] > label p,
div.st-key-rep_form_radio div[role="radiogroup"] > div[data-selected="true"] > label span,
div.st-key-rep_form_radio div[role="radiogroup"] > label:has(input:checked) p,
div.st-key-rep_form_radio div[role="radiogroup"] > label:has(input:checked) span {{
    color: #FFFFFF !important;
    -webkit-text-fill-color: #FFFFFF !important;
    font-weight: 700 !important;
}}

/* التبويبات الفرعية st.tabs */
.stTabs [data-baseweb="tab-list"] {{
    display: flex !important;
    width: 100% !important;
    gap: 8px !important;
    direction: {T['dir']} !important;
    background: {T['bg_card']} !important;
    padding: 6px !important;
    border-radius: 10px !important;
    border: 1px solid {T['border']} !important;
    margin-bottom: 16px !important;
}}
.stTabs [data-baseweb="tab-highlight"],
.stTabs [data-baseweb="tab-border"] {{
    display: none !important;
}}
.stTabs button[data-baseweb="tab"] {{
    flex: 1 1 0% !important;
    justify-content: center !important;
    align-items: center !important;
    background: {T['bg_subtle']} !important;
    border: 1px solid {T['border']} !important;
    border-radius: 7px !important;
    padding: 9px 12px !important;
    min-height: 40px !important;
    opacity: 1 !important;
}}
.stTabs button[data-baseweb="tab"] p,
.stTabs button[data-baseweb="tab"] span {{
    color: {T['text_secondary']} !important;
    -webkit-text-fill-color: {T['text_secondary']} !important;
    font-size: 13.5px !important;
    font-weight: 600 !important;
    opacity: 1 !important;
    margin: 0 !important;
}}
.stTabs button[data-baseweb="tab"]:hover {{
    background: {T['hover_row']} !important;
    border-color: {T['primary']} !important;
}}
.stTabs button[data-baseweb="tab"][aria-selected="true"] {{
    background: {T['primary']} !important;
    border: 1px solid {T['primary']} !important;
}}
.stTabs button[data-baseweb="tab"][aria-selected="true"] p,
.stTabs button[data-baseweb="tab"][aria-selected="true"] span {{
    color: #FFFFFF !important;
    -webkit-text-fill-color: #FFFFFF !important;
    font-weight: 700 !important;
}}

/* تسميات الحقول وعناصر النماذج */
div[data-testid="stWidgetLabel"] p,
div[data-testid="stWidgetLabel"] label {{
    color: {T['text_label']} !important;
    -webkit-text-fill-color: {T['text_label']} !important;
    font-size: 13px !important;
    font-weight: 600 !important;
    margin-bottom: 4px !important;
}}

div[data-baseweb="select"] > div,
div[data-baseweb="input"],
div[data-baseweb="base-input"],
div[data-baseweb="textarea"],
.stTextInput > div > div,
.stNumberInput > div > div,
.stDateInput > div > div,
.stSelectbox > div > div,
.stMultiSelect > div > div {{
    background: {T['bg_card']} !important;
    background-color: {T['bg_card']} !important;
    border-color: {T['border']} !important;
    border-radius: 7px !important;
    color: {T['text_primary']} !important;
}}

div[data-baseweb="select"] > div:focus-within,
div[data-baseweb="input"]:focus-within,
div[data-baseweb="base-input"]:focus-within,
div[data-baseweb="textarea"]:focus-within {{
    border-color: {T['primary']} !important;
    box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.14) !important;
}}

div[data-baseweb="select"] div,
div[data-baseweb="input"] div,
div[data-baseweb="base-input"] div,
div[data-baseweb="textarea"] div {{
    background: transparent !important;
    background-color: transparent !important;
}}

input, textarea,
div[data-baseweb="select"] span:not([data-testid="stIconMaterial"]),
div[data-baseweb="select"] div {{
    color: {T['text_primary']} !important;
    -webkit-text-fill-color: {T['text_primary']} !important;
    font-size: 13.5px !important;
    font-weight: 500 !important;
    background: transparent !important;
}}

div[data-baseweb="input"]:has(input:disabled),
div[data-baseweb="base-input"]:has(input:disabled),
div[data-baseweb="select"]:has(input:disabled) > div,
div[data-baseweb="textarea"]:has(textarea:disabled) {{
    background-color: {T['bg_readonly']} !important;
    background: {T['bg_readonly']} !important;
    border-color: {T['border']} !important;
}}

input:disabled, textarea:disabled {{
    color: {T['text_secondary']} !important;
    -webkit-text-fill-color: {T['text_secondary']} !important;
    opacity: 1 !important;
}}

/* القوائم المنبثقة والتقويم */
ul[data-baseweb="menu"],
div[data-baseweb="popover"] > div,
div[role="listbox"],
div[data-baseweb="calendar"] {{
    background: {T['bg_card']} !important;
    background-color: {T['bg_card']} !important;
    border: 1px solid {T['border']} !important;
    color: {T['text_primary']} !important;
    box-shadow: {T['popover_shadow']} !important;
}}
ul[data-baseweb="menu"] li,
div[role="option"] {{
    background: {T['bg_card']} !important;
    color: {T['text_primary']} !important;
}}
ul[data-baseweb="menu"] li:hover,
div[role="option"]:hover {{
    background: {T['hover_row']} !important;
    color: {T['text_strong']} !important;
}}
ul[data-baseweb="menu"] li[aria-selected="true"],
div[role="option"][aria-selected="true"] {{
    background: {T['pill_bg']} !important;
    color: {T['pill_fg']} !important;
    font-weight: 700 !important;
}}
div[data-baseweb="calendar"] * {{
    color: {T['text_primary']} !important;
}}

/* MultiSelect tags */
span[data-baseweb="tag"] {{
    background-color: {T['pill_bg']} !important;
    border: 1px solid {T['pill_bd']} !important;
    color: {T['pill_fg']} !important;
}}
span[data-baseweb="tag"] span {{
    color: {T['pill_fg']} !important;
    -webkit-text-fill-color: {T['pill_fg']} !important;
}}

/* Radio & Checkbox */
div[data-testid="stRadio"] label p,
div[data-testid="stCheckbox"] label p {{
    color: {T['text_primary']} !important;
    -webkit-text-fill-color: {T['text_primary']} !important;
    font-weight: 500 !important;
}}

/* التنبيهات */
div[data-testid="stAlert"] {{
    border-radius: 7px !important;
    border-width: 1px !important;
    {T['accent_w_side']}: 4px !important;
}}
div[data-testid="stAlert"] p {{
    font-weight: 500 !important;
    font-size: 13.5px !important;
}}

/* الأزرار */
.stButton > button,
.stDownloadButton > button,
div[data-testid="stFormSubmitButton"] > button {{
    border-radius: 7px !important;
    font-weight: 600 !important;
    font-size: 13.5px !important;
    border: 1px solid {T['border']} !important;
    background: {T['bg_card']} !important;
    color: {T['text_primary']} !important;
    min-height: 40px !important;
    transition: all 0.15s ease !important;
}}
.stButton > button p, .stDownloadButton > button p, div[data-testid="stFormSubmitButton"] > button p {{
    color: {T['text_primary']} !important;
    -webkit-text-fill-color: {T['text_primary']} !important;
}}
.stButton > button:hover, .stDownloadButton > button:hover, div[data-testid="stFormSubmitButton"] > button:hover {{
    border-color: {T['primary']} !important;
    background: {T['bg_subtle']} !important;
}}
.stButton > button[kind="primary"],
.stButton > button[data-testid="stBaseButton-primary"],
.stDownloadButton > button[kind="primary"],
.stDownloadButton > button[data-testid="stBaseButton-primary"],
div[data-testid="stFormSubmitButton"] > button[kind="primary"],
div[data-testid="stFormSubmitButton"] > button[kind="primaryFormSubmit"],
div[data-testid="stFormSubmitButton"] > button[data-testid="stBaseButton-primaryFormSubmit"] {{
    background: {T['primary']} !important;
    background-color: {T['primary']} !important;
    border: 1px solid {T['primary']} !important;
    color: #FFFFFF !important;
}}
.stButton > button[kind="primary"] p,
.stButton > button[data-testid="stBaseButton-primary"] p,
.stDownloadButton > button[kind="primary"] p,
.stDownloadButton > button[data-testid="stBaseButton-primary"] p,
div[data-testid="stFormSubmitButton"] > button[kind="primary"] p,
div[data-testid="stFormSubmitButton"] > button[kind="primaryFormSubmit"] p,
div[data-testid="stFormSubmitButton"] > button[data-testid="stBaseButton-primaryFormSubmit"] p {{
    color: #FFFFFF !important;
    -webkit-text-fill-color: #FFFFFF !important;
}}
.stButton > button[kind="primary"]:hover,
.stButton > button[data-testid="stBaseButton-primary"]:hover,
.stDownloadButton > button[kind="primary"]:hover,
div[data-testid="stFormSubmitButton"] > button[kind="primary"]:hover,
div[data-testid="stFormSubmitButton"] > button[kind="primaryFormSubmit"]:hover,
div[data-testid="stFormSubmitButton"] > button[data-testid="stBaseButton-primaryFormSubmit"]:hover {{
    background: {T['primary_hover']} !important;
    border-color: {T['primary_hover']} !important;
}}

/* بطاقات المؤشرات والحاويات */
div[data-testid="stMetric"] {{
    background: {T['bg_card']} !important;
    border: 1px solid {T['border']} !important;
    border-radius: 9px;
    padding: 12px 14px;
}}
div[data-testid="stMetricLabel"] p {{ font-size: 12.5px !important; color: {T['text_muted']} !important; font-weight: 600 !important; }}
div[data-testid="stMetricValue"] div {{ font-size: 22px !important; font-weight: 700 !important; color: {T['text_strong']} !important; }}

div[data-testid="stExpander"],
div[data-testid="stVerticalBlockBorderWrapper"],
[class*="st-key-ent_card_"],
div.st-key-exec_section_01,
div.st-key-login_form_card {{
    background: {T['bg_card']} !important;
    background-color: {T['bg_card']} !important;
    border-radius: 10px !important;
    border: 1px solid {T['border']} !important;
    box-shadow: {T['shadow']} !important;
}}
[class*="st-key-ent_card_"],
div.st-key-exec_section_01,
div.st-key-login_form_card {{
    padding: 20px 24px !important;
}}
div[data-testid="stExpander"] summary {{
    background: {T['bg_subtle']} !important;
}}
div[data-testid="stExpander"] summary p {{ color: {T['text_primary']} !important; font-weight: 600 !important; }}

/* File Uploader */
section[data-testid="stFileUploaderDropzone"] {{
    background: {T['bg_subtle']} !important;
    border: 1px dashed {T['border_hover']} !important;
    border-radius: 8px !important;
    color: {T['text_secondary']} !important;
}}
section[data-testid="stFileUploaderDropzone"] * {{
    color: {T['text_secondary']} !important;
}}

h1, h2, h3, h4 {{ color: {T['text_strong']} !important; font-weight: 700 !important; }}
.stMarkdown p, .stMarkdown li, .stCaption, .stCaption p, small {{ color: {T['text_label']} !important; font-size: 13.5px !important; }}

/* الشريط الجانبي وحمايته عند الطي في RTL/LTR */
section[data-testid="stSidebar"] {{
    direction: {T['dir']};
    text-align: {T['align']};
    background: {T['bg_canvas']} !important;
    border-right: 1px solid {T['border']} !important;
    border-left: 1px solid {T['border']} !important;
}}
section[data-testid="stSidebar"][aria-expanded="false"],
section[data-testid="stSidebar"][data-collapsed="true"] {{
    overflow: hidden !important;
    border: none !important;
    box-shadow: none !important;
    visibility: hidden !important;
    pointer-events: none !important;
}}
.sb-header {{
    padding: 12px 14px; background: {T['bg_card']};
    border: 1px solid {T['border']}; border-radius: 10px; margin-bottom: 12px;
    box-shadow: {T['shadow']};
}}
.sb-user-card {{
    padding: 18px 14px;
    background: {T['bg_card']};
    border: 1px solid {T['border']};
    border-radius: 10px;
    text-align: center;
    margin-bottom: 10px;
    box-shadow: {T['shadow']};
}}
.sb-user-eyebrow {{
    font-family: 'Inter', sans-serif !important;
    font-size: 10.5px;
    font-weight: 700;
    letter-spacing: 0.6px;
    color: {T['text_muted']};
    text-transform: uppercase;
}}
.sb-user-name {{
    font-size: 16px;
    font-weight: 700;
    color: {T['text_strong']};
    margin-top: 6px;
}}
.sb-role-pill {{
    display: inline-block;
    margin-top: 8px;
    padding: 4px 14px;
    border-radius: 999px;
    background: {T['pill_bg']};
    border: 1px solid {T['pill_bd']};
    color: {T['pill_fg']};
    font-size: 12px;
    font-weight: 600;
}}
.sb-scope-text {{
    margin-top: 8px;
    font-size: 12px;
    color: {T['text_muted']};
    font-weight: 500;
}}
div.st-key-sidebar_logout_btn button {{
    background: {T['bg_card']} !important;
    border: 1px solid {T['border']} !important;
    border-radius: 10px !important;
    color: {T['text_primary']} !important;
    box-shadow: {T['shadow']} !important;
    min-height: 42px !important;
}}
div.st-key-sidebar_logout_btn button:hover {{
    background: {T['bg_subtle']} !important;
    border-color: {T['primary']} !important;
    color: {T['primary']} !important;
}}
.sb-kpi-box {{
    background: {T['bg_card']}; border: 1px solid {T['border']};
    border-radius: 9px; padding: 10px 12px; margin-bottom: 10px;
}}
.sb-kpi-label {{ font-size: 11.5px; font-weight: 600; color: {T['text_muted']}; }}
.sb-kpi-val {{ font-size: 20px; font-weight: 700; color: {T['text_strong']}; margin-top: 2px; }}
.sb-bar-track {{ width: 100%; height: 6px; background: {T['border']}; border-radius: 99px; overflow: hidden; margin-top: 8px; }}
.sb-bar-fill {{ height: 100%; background: {T['primary']}; border-radius: 99px; }}

/* لافتات الحالة المشتركة */
.closed-banner {{ background: {T['nc_row_bg']}; color: {T['nc_row_fg']}; border: 1px solid #FECACA; {T['accent_w_side']}: 4px solid #B91C1C; padding: 12px 16px; border-radius: 8px; font-weight: 600; font-size: 13.5px; margin-bottom: 12px; }}
.draft-banner {{ background: #FFFBEB; color: #92400E; border: 1px solid #FDE68A; {T['accent_w_side']}: 4px solid #B45309; padding: 12px 16px; border-radius: 8px; font-weight: 600; font-size: 13.5px; margin-bottom: 12px; }}
.approved-plan-banner {{ background: #F0FDF4; color: #166534; border: 1px solid #BBF7D0; {T['accent_w_side']}: 4px solid #15803D; padding: 12px 16px; border-radius: 8px; font-weight: 600; font-size: 13.5px; margin-bottom: 12px; }}
.section-header {{ font-size: 18px; font-weight: 700; color: {T['text_strong']}; background: {T['bg_card']}; border: 1px solid {T['border']}; {T['accent_w_side']}: 4px solid {T['primary']}; border-radius: 10px; padding: 14px 18px; margin-bottom: 16px; }}
code {{ background: {T['code_bg']} !important; color: {T['code_fg']} !important; border: 1px solid {T['border']}; padding: 2px 6px; border-radius: 5px; font-family: 'Inter', monospace !important; direction: ltr; unicode-bidi: isolate; }}

/* مكونات Classic Enterprise الموحدة */
.ent-page-banner {{
    background: {T['bg_card']};
    border: 1px solid {T['border']};
    {T['accent_side']}: 4px solid {T['primary']};
    border-radius: 10px;
    padding: 16px 22px;
    margin-bottom: 16px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 12px;
    box-shadow: {T['shadow']};
}}
.ent-page-title {{ font-size: 18px; font-weight: 700; color: {T['text_strong']}; margin: 0; line-height: 1.4; }}
.ent-page-sub {{ font-size: 13px; color: {T['text_muted']}; margin-top: 3px; font-weight: 500; }}
.ent-page-badge {{
    background: {T['bg_subtle']}; border: 1px solid {T['border']}; color: {T['pill_fg']};
    padding: 5px 12px; border-radius: 6px; font-size: 12px; font-weight: 600;
    font-family: 'Inter', 'IBM Plex Sans Arabic', sans-serif !important;
}}
.ent-card-header {{
    display: flex; align-items: center; justify-content: space-between;
    gap: 14px; padding: 0 0 14px 0; margin-bottom: 10px;
    border-bottom: 1px solid {T['border']}; flex-wrap: wrap;
}}
.ent-header-title-group {{ display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }}
.ent-step-badge {{
    display: inline-flex; align-items: center; justify-content: center;
    width: 34px; height: 34px; border-radius: 7px;
    background-color: {T['primary']}; color: #FFFFFF !important; -webkit-text-fill-color: #FFFFFF !important;
    font-family: 'Inter', sans-serif !important; font-size: 13px; font-weight: 600;
    font-variant-numeric: tabular-nums; flex-shrink: 0;
}}
.ent-header-title {{ margin: 0; font-size: 16.5px; font-weight: 700; color: {T['text_strong']} !important; line-height: 1.4; }}
.ent-header-sub {{ font-size: 12.5px; color: {T['text_muted']} !important; font-weight: 500; }}
.ent-header-meta {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
.ent-status-badge {{
    display: inline-flex; align-items: center; gap: 6px; padding: 4px 12px;
    border-radius: 999px; font-size: 12.5px; font-weight: 600; white-space: nowrap;
}}
.ent-status-dot {{ width: 6px; height: 6px; border-radius: 50%; flex-shrink: 0; }}
.ent-code-tag {{
    display: inline-flex; align-items: center; padding: 4px 10px; border-radius: 6px;
    background-color: {T['bg_subtle']}; border: 1px solid {T['border']}; color: {T['text_muted']} !important;
    font-family: 'Inter', monospace !important; font-size: 12px; font-weight: 500;
    direction: ltr; unicode-bidi: isolate; white-space: nowrap;
}}
.ent-section-heading {{
    margin: 6px 0 4px 0; font-size: 14px; font-weight: 700; color: {T['pill_fg']} !important;
    display: flex; align-items: center; gap: 8px;
}}
.ent-section-bar {{
    display: inline-block; width: 3px; height: 15px; border-radius: 2px;
    background-color: {T['primary']}; flex-shrink: 0;
}}
.ent-info-label {{ font-size: 13px; font-weight: 600; color: {T['text_label']} !important; margin-bottom: 5px; display: block; }}
.ent-info-pill {{
    min-height: 40px; padding: 8px 14px; border-radius: 7px;
    background-color: {T['bg_subtle']}; border: 1px solid {T['border']};
    display: flex; align-items: center; flex-wrap: wrap; gap: 8px; font-size: 13px; color: {T['text_primary']};
}}
.ent-info-pill-k {{ color: {T['text_muted']} !important; font-weight: 500; }}
.ent-info-pill-v {{ color: {T['text_primary']} !important; font-weight: 600; }}
.ent-info-pill-num {{ font-family: 'Inter', sans-serif !important; font-variant-numeric: tabular-nums; direction: ltr; unicode-bidi: isolate; }}
.ent-info-sep {{ color: {T['border_hover']}; margin: 0 2px; }}
.ent-notice {{ display: flex; flex-direction: column; gap: 2px; padding: 12px 16px; border-radius: 7px; margin: 4px 0 8px 0; }}
.ent-notice-title {{ font-size: 13.5px; font-weight: 600; margin: 0; }}
.ent-notice-body {{ font-size: 13px; margin: 0; line-height: 1.55; }}
.ent-divider {{ border: 0; border-top: 1px solid {T['border']}; margin: 10px 0 6px 0; }}
.ent-kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin-bottom: 16px; }}
.ent-kpi-card {{ background: {T['bg_card']}; border: 1px solid {T['border']}; border-radius: 9px; padding: 14px 16px; }}
.ent-kpi-label {{ font-size: 12px; color: {T['text_muted']}; font-weight: 600; }}
.ent-kpi-value {{
    font-size: 24px;
    font-weight: 700;
    margin-top: 4px;
    color: {T['text_strong']};
    font-variant-numeric: tabular-nums;
    direction: ltr;
    unicode-bidi: isolate;
    display: inline-block;
}}
.ent-kpi-sub {{ font-size: 11.5px; font-weight: 600; margin-top: 2px; color: {T['text_muted']}; }}

/* تنسيق صندوق رفع الملفات وبطاقة المراجع الشخصية */
[data-testid="stFileUploaderDropzone"] {{
    background-color: {T['bg_subtle']} !important;
    border: 1.5px dashed {T['border_hover']} !important;
    border-radius: 8px !important;
    padding: 12px 14px !important;
}}
[data-testid="stFileUploaderDropzone"] section {{
    gap: 10px !important;
}}
[data-testid="stFileUploaderDropzone"] small,
[data-testid="stFileUploaderDropzone"] span {{
    color: {T['text_muted']} !important;
}}
[data-testid="stFileUploaderDropzone"] button {{
    background-color: {T['bg_card']} !important;
    border: 1px solid {T['border']} !important;
    color: {T['text_primary']} !important;
    border-radius: 6px !important;
    padding: 4px 12px !important;
    white-space: nowrap !important;
}}
.aud-card {{
    background: {T['bg_subtle']};
    border: 1px solid {T['border']};
    border-radius: 10px;
    overflow: hidden;
    margin-bottom: 12px;
}}
.aud-card-top {{
    background: linear-gradient(135deg, #183B63 0%, #102A43 100%);
    color: #FFFFFF;
    padding: 14px 16px;
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 10px;
    flex-wrap: wrap;
}}
.aud-card-tag {{
    font-size: 11px;
    font-weight: 600;
    color: rgba(255, 255, 255, 0.82);
    letter-spacing: 0.03em;
}}
.aud-card-name {{
    font-size: 17.5px;
    font-weight: 700;
    color: #FFFFFF;
    margin-top: 3px;
}}
.aud-card-job {{
    font-size: 12.5px;
    color: rgba(255, 255, 255, 0.85);
    margin-top: 2px;
}}
.aud-meta-grid {{
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
    padding: 14px 16px;
}}
.aud-meta-box {{
    background: {T['bg_card']};
    border: 1px solid {T['border']};
    border-radius: 7px;
    padding: 8px 11px;
}}
.aud-meta-k {{
    display: block;
    font-size: 11px;
    font-weight: 600;
    color: {T['text_muted']};
}}
.aud-meta-v {{
    display: inline-block;
    font-size: 13px;
    font-weight: 700;
    color: {T['text_strong']};
    margin-top: 2px;
}}
.aud-meta-scope {{
    margin: 0 16px 14px;
    padding: 9px 12px;
    background: {T['bg_card']};
    border: 1px solid {T['border']};
    border-radius: 7px;
    font-size: 12.5px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
}}

/* جدول قائمة بنود المراجعة القياسية (Stitch Checklist) */
.chk-table-wrap {{
    width: 100%;
    border: 1px solid {T['border']};
    border-radius: 8px;
    overflow-x: auto;
    background-color: {T['bg_card']};
    margin: 6px 0 14px 0;
}}
.chk-table {{
    width: 100%;
    border-collapse: collapse;
    text-align: {T['align']};
    font-size: 13.5px;
    table-layout: fixed;
    direction: {T['dir']};
}}
.chk-table thead {{
    background-color: {T['thead_bg']};
    color: #FFFFFF;
}}
.chk-table th {{
    padding: 13px 14px;
    font-size: 13px;
    font-weight: 600;
    color: #FFFFFF !important;
    -webkit-text-fill-color: #FFFFFF !important;
    vertical-align: middle;
    {T['cell_div_side']}: 1px solid rgba(255, 255, 255, 0.12);
    text-align: {T['align']};
}}
.chk-table th:last-child {{
    {T['cell_div_side']}: none;
}}
.chk-th-sub {{
    display: block;
    font-size: 11px;
    font-weight: 400;
    color: rgba(255, 255, 255, 0.80) !important;
    -webkit-text-fill-color: rgba(255, 255, 255, 0.80) !important;
    margin-top: 2px;
}}
.chk-table td {{
    padding: 13px 14px;
    color: {T['text_primary']};
    border-bottom: 1px solid {T['border']};
    {T['cell_div_side']}: 1px solid {T['border_soft']};
    vertical-align: top;
    line-height: 1.65;
    word-wrap: break-word;
    overflow-wrap: break-word;
}}
.chk-table td:last-child {{
    {T['cell_div_side']}: none;
}}
.chk-table tbody tr:nth-child(even) {{
    background-color: {T['zebra_row']};
}}
.chk-table tbody tr:last-child td {{
    border-bottom: none;
}}
.chk-table tbody tr:hover {{
    background-color: {T['hover_row']};
}}
.chk-table tbody tr.chk-row-nc {{
    background-color: {T['nc_row_bg']} !important;
}}
.chk-table tbody tr.chk-row-nc:hover {{
    background-color: {T['nc_row_hover']} !important;
}}
.chk-table tbody tr.chk-row-nc td {{
    color: {T['nc_row_fg']};
}}
.chk-col-index {{ width: 52px; text-align: center !important; }}
.chk-col-doc {{ width: 112px; text-align: {T['align']}; }}
.chk-col-item {{ width: 34%; }}
.chk-col-evidence {{ width: 36%; }}
.chk-col-status {{ width: 118px; text-align: center !important; }}
.chk-col-action {{ width: 140px; text-align: center !important; }}
.chk-row-num {{
    font-family: 'Inter', sans-serif !important;
    font-size: 13px;
    font-weight: 600;
    color: {T['text_muted']};
    font-variant-numeric: tabular-nums;
}}
.chk-doc-pill {{
    display: inline-flex;
    align-items: center;
    padding: 3px 9px;
    border-radius: 5px;
    background-color: {T['bg_subtle']};
    border: 1px solid {T['border']};
    color: {T['pill_fg']};
    font-family: 'Inter', sans-serif !important;
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 0.02em;
    direction: ltr;
    unicode-bidi: isolate;
    white-space: nowrap;
}}
.chk-ltr {{
    font-family: 'Inter', sans-serif !important;
    font-size: 12.5px;
    font-weight: 500;
    font-variant-numeric: tabular-nums;
    direction: ltr;
    unicode-bidi: isolate;
}}
.chk-status-pill {{
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 5px;
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
    white-space: nowrap;
}}
.chk-status-ok {{
    background-color: #ECFDF5;
    border: 1px solid #A7F3D0;
    color: #047857;
}}
.chk-status-nc {{
    background-color: #FEE2E2;
    border: 1px solid #FECACA;
    color: #B91C1C;
}}
.chk-status-na {{
    background-color: {T['bg_readonly']};
    border: 1px solid {T['border']};
    color: {T['text_label']};
}}
.chk-status-empty {{
    background-color: #FFFBEB;
    border: 1px solid #FDE68A;
    color: #B45309;
}}
.chk-status-info {{
    background-color: #EFF6FF;
    border: 1px solid #BFDBFE;
    color: #1D4ED8;
}}
.ent-table {{
    table-layout: auto;
}}
.ent-table th {{
    white-space: nowrap;
}}
.ent-cell-c {{
    text-align: center !important;
}}
.ent-pager-bar {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 10px;
    padding: 8px 14px;
    margin: 4px 0 8px 0;
    background-color: {T['bg_subtle']};
    border: 1px solid {T['border']};
    border-radius: 8px;
    font-size: 12.5px;
    color: {T['text_muted']};
}}
.ent-pager-bar strong {{
    color: {T['text_strong']};
}}
.chk-action-pill {{
    display: inline-flex;
    align-items: center;
    padding: 3px 9px;
    border-radius: 5px;
    background-color: {T['bg_card']};
    border: 1px solid #FECACA;
    color: #B91C1C;
    font-family: 'Inter', sans-serif !important;
    font-size: 12px;
    font-weight: 600;
    direction: ltr;
    unicode-bidi: isolate;
}}
.chk-action-empty {{
    color: {T['text_muted']};
    font-family: 'Inter', sans-serif !important;
    font-size: 13px;
    font-weight: 500;
}}
@media (max-width: 900px) {{
    .chk-table {{
        table-layout: auto;
        min-width: 860px;
    }}
}}
</style>"""


def get_scoped_light_enterprise_css(scope_key: str) -> str:
    """حماية وتطبيق تنسيق Classic Enterprise على حاوية محددة عبر key."""
    safe_key = "".join(c for c in str(scope_key or "") if c.isalnum() or c in ("-", "_"))
    if not safe_key:
        return ""
    T = _get_tokens()
    s = f"div.st-key-{safe_key}"
    return f"""<style>
{s} {{
    direction: {T['dir']} !important;
    text-align: {T['align']} !important;
    background-color: {T['bg_card']} !important;
    border: 1px solid {T['border']} !important;
    border-radius: 10px !important;
    padding: 20px 24px 24px 24px !important;
    box-shadow: {T['shadow']} !important;
}}
{s} > div[data-testid="stVerticalBlockBorderWrapper"] {{
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    padding: 0 !important;
}}
</style>"""


def render_page_header(title: str, subtitle: str = "", badge_text: str = ""):
    """عرض ترويسة الصفحة القياسية بنمط Classic Enterprise الفاتح."""
    sub_html = f'<div class="ent-page-sub">{_format_bidi_text(subtitle)}</div>' if subtitle else ""
    badge_html = f'<div class="ent-page-badge" dir="ltr">{_esc(badge_text)}</div>' if badge_text else ""
    st.html(
        f'<div class="ent-page-banner">'
        f'  <div><div class="ent-page-title">{_format_bidi_text(title)}</div>{sub_html}</div>'
        f'  {badge_html}'
        f'</div>'
    )


def render_enterprise_section_header(
    num_badge: str,
    title: str,
    subtitle: str = "",
    status_label: str = "",
    status_tone: str = "neutral",
    code_ref: str = "",
    summary_pills: list[tuple[str, str, bool]] | None = None,
    title_en_suffix: str = "",
):
    """عرض ترويسة القسم بنمط Classic Enterprise مع شارة الحالة، شارات الملخص، والمرجع الفني."""
    tone_styles = {
        "amber": ("#FFFBEB", "#FDE68A", "#B45309"),
        "danger": ("#FEF2F2", "#FECACA", "#B91C1C"),
        "success": ("#F0FDF4", "#BBF7D0", "#15803D"),
        "emerald": ("#ECFDF5", "#A7F3D0", "#047857"),
        "neutral": ("#F8FAFC", "#CBD5E1", "#183B63"),
    }
    bg, bd, fg = tone_styles.get(status_tone, tone_styles["neutral"])

    pills_html = ""
    if summary_pills:
        pill_parts = []
        check_svg = (
            '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            'stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            '<polyline points="20 6 9 17 4 12"/></svg>'
        )
        for p_text, p_tone, with_check in summary_pills:
            p_bg, p_bd, p_fg = tone_styles.get(p_tone, tone_styles["neutral"])
            icon_s = check_svg if with_check else ""
            pill_parts.append(
                f'<span class="ent-status-badge" style="background-color:{p_bg};border:1px solid {p_bd};color:{p_fg};">'
                f'{icon_s}<span>{_esc(p_text)}</span>'
                f'</span>'
            )
        pills_html = "".join(pill_parts)

    status_html = ""
    if status_label:
        status_html = (
            f'<span class="ent-status-badge" style="background-color:{bg};border:1px solid {bd};color:{fg};">'
            f'<span class="ent-status-dot" style="background-color:{fg};"></span>'
            f'{_esc(status_label)}'
            f'</span>'
        )

    T = _get_tokens()
    code_html = f'<span class="ent-code-tag" dir="ltr">{_esc(code_ref)}</span>' if code_ref else ""
    sub_html = f'<span class="ent-header-sub">{_esc(subtitle)}</span>' if subtitle else ""
    show_en_suffix = bool(title_en_suffix) and (get_lang() != "en")
    en_suffix_html = (
        f' <span style="font-family:\'Inter\',sans-serif;font-weight:600;font-size:15px;color:{T["text_muted"]};" dir="ltr">{_esc(title_en_suffix)}</span>'
        if show_en_suffix
        else ""
    )

    st.html(
        f'<div class="ent-card-header">'
        f'  <div class="ent-header-title-group">'
        f'    <span class="ent-step-badge">{_esc(num_badge)}</span>'
        f'    <div class="ent-header-title">{_esc(title)}{en_suffix_html}</div>'
        f'    {sub_html}'
        f'  </div>'
        f'  <div class="ent-header-meta">{pills_html}{status_html}{code_html}</div>'
        f'</div>'
    )


def render_enterprise_section_heading(title: str):
    """عرض عنوان فرعي لمجموعة حقول مع الشريط الجانبي الكحلي."""
    st.html(
        f'<div class="ent-section-heading">'
        f'  <span class="ent-section-bar"></span>'
        f'  <span>{_esc(title)}</span>'
        f'</div>'
    )


def render_enterprise_info_pill(label: str, pairs: list[tuple[str, str, bool]]):
    """عرض كبسولة بيانات مرجعية للقراءة فقط بتصميم موحد مع ارتفاع الحقول."""
    parts = []
    for idx, (k, v, is_ltr_num) in enumerate(pairs):
        if idx > 0:
            parts.append('<span class="ent-info-sep">|</span>')
        num_cls = " ent-info-pill-num" if is_ltr_num else ""
        dir_attr = ' dir="ltr"' if is_ltr_num else ""
        parts.append(
            f'<span>'
            f'<span class="ent-info-pill-k">{_esc(k)} </span>'
            f'<span class="ent-info-pill-v{num_cls}"{dir_attr}>{_esc(v)}</span>'
            f'</span>'
        )
    st.html(
        f'<div>'
        f'  <span class="ent-info-label">{_esc(label)}</span>'
        f'  <div class="ent-info-pill" role="status">{"".join(parts)}</div>'
        f'</div>'
    )


def render_enterprise_notice(title: str, body: str, tone: str = "amber"):
    """عرض لافتة حالة موحدة (تنبيه مسودة، إغلاق نهائي، متابعة، أو معلومة)."""
    T = _get_tokens()
    if get_theme() == "dark":
        tone_map = {
            "amber": ("rgba(217, 119, 6, 0.14)", "rgba(251, 191, 36, 0.35)", "#F59E0B", "#FDE68A", "#FEF3C7"),
            "danger": ("rgba(220, 38, 38, 0.15)", "rgba(248, 113, 113, 0.35)", "#EF4444", "#FCA5A5", "#FEE2E2"),
            "info": ("rgba(37, 99, 235, 0.14)", "rgba(96, 165, 250, 0.35)", "#3B82F6", "#93C5FD", "#E2E8F0"),
            "success": ("rgba(22, 163, 74, 0.15)", "rgba(74, 222, 128, 0.35)", "#22C55E", "#86EFAC", "#DCFCE7"),
        }
    else:
        tone_map = {
            "amber": ("#FFFBEB", "#FDE68A", "#B45309", "#92400E", "#78350F"),
            "danger": ("#FEF2F2", "#FECACA", "#B91C1C", "#991B1B", "#7F1D1D"),
            "info": ("#F8FAFC", "#CBD5E1", "#183B63", "#183B63", "#334155"),
            "success": ("#F0FDF4", "#BBF7D0", "#15803D", "#166534", "#14532D"),
        }
    bg, bd, accent, title_c, body_c = tone_map.get(tone, tone_map["info"])
    st.html(
        f'<div class="ent-notice" role="note" '
        f'style="background-color:{bg};border:1px solid {bd};{T["accent_side"]}:4px solid {accent};">'
        f'  <div class="ent-notice-title" style="color:{title_c};">{_esc(title)}</div>'
        f'  <div class="ent-notice-body" style="color:{body_c};">{_esc(body)}</div>'
        f'</div>'
    )


def render_enterprise_divider():
    st.html('<hr class="ent-divider" />')


def render_kpi_strip(cards: list[dict]):
    """عرض شريط مؤشرات موحد (label, value, sub, value_color اختياري)."""
    T = _get_tokens()
    is_dark = get_theme() == "dark"
    dark_color_remap = {
        "#0F172A": "#F8FAFC",
        "#1E293B": "#E2E8F0",
        "#183B63": "#93C5FD",
        "#64748B": "#94A3B8",
    }
    items_html = []
    for c in cards:
        raw_v = str(c.get("value_color") or T["text_strong"]).upper()
        raw_s = str(c.get("sub_color") or T["text_muted"]).upper()
        v_color = _esc(dark_color_remap.get(raw_v, raw_v) if is_dark else raw_v)
        s_color = _esc(dark_color_remap.get(raw_s, raw_s) if is_dark else raw_s)
        sub_txt = _esc(c.get("sub") or "")
        sub_block = f'<div class="ent-kpi-sub" style="color:{s_color};">{sub_txt}</div>' if sub_txt else ""
        items_html.append(
            f'<div class="ent-kpi-card">'
            f'  <div class="ent-kpi-label">{_esc(c.get("label"))}</div>'
            f'  <div class="ent-kpi-value" style="color:{v_color};">{_esc(c.get("value"))}</div>'
            f'  {sub_block}'
            f'</div>'
        )
    st.html(f'<div class="ent-kpi-grid">{"".join(items_html)}</div>')


_LTR_SEGMENT_RE = re.compile(
    r"(\([A-Za-z0-9][A-Za-z0-9\s\.\-\_\/:,&']*[A-Za-z0-9]\)"
    r"|\b[A-Za-z]+(?:[\s\.\-\_\/:,]+[A-Za-z0-9]+)+\b"
    r"|\b[A-Za-z0-9]+[\-\_\/][A-Za-z0-9\-\_\/]+\b"
    r"|\b\d{2,4}[\/\-]\d{1,2}[\/\-]\d{2,4}\b"
    r"|\b[A-Za-z]{2,}\b)"
)


def _format_bidi_text(raw_text: str) -> str:
    """تأمين النص بـ html.escape وعزل المقاطع الإنجليزية والأكواد والتواريخ بـ dir='ltr' بأمان."""
    txt = str(raw_text or "")
    if not txt:
        return ""
    out = []
    pos = 0
    for m in _LTR_SEGMENT_RE.finditer(txt):
        if m.start() > pos:
            out.append(_esc(txt[pos:m.start()]))
        seg = m.group(0)
        out.append(f'<span class="chk-ltr" dir="ltr">{_esc(seg)}</span>')
        pos = m.end()
    if pos < len(txt):
        out.append(_esc(txt[pos:]))
    return "".join(out)


def render_checklist_html_table(df):
    """عرض جدول قائمة المراجعة القياسية بتصميم Stitch المفرود والآمن مع عزل النصوص الإنجليزية."""
    rows_html = []
    for _, r in df.iterrows():
        idx_val = _esc(r["م"])
        doc_val = str(r["كود الوثيقة"] or "").strip()
        q_html = _format_bidi_text(r["بند المراجعة"])
        ev_val = str(r["ما تم التحقق منه (الدلائل)"] or "").strip()
        ev_html = _format_bidi_text(ev_val) if ev_val else '<span class="chk-action-empty">—</span>'
        st_val = str(r["الحالة"] or "").strip()
        act_val = str(r["رقم الإجراء"] or "").strip()

        doc_html = (
            f'<span class="chk-doc-pill" dir="ltr">{_esc(doc_val)}</span>'
            if doc_val
            else '<span class="chk-action-empty">—</span>'
        )

        row_cls = ""
        if st_val == "غير مطابق":
            row_cls = ' class="chk-row-nc"'
            st_html = f'<span class="chk-status-pill chk-status-nc">{_esc(t("غير مطابق"))}</span>'
        elif st_val == "مطابق":
            st_html = f'<span class="chk-status-pill chk-status-ok">{_esc(t("مطابق"))}</span>'
        elif st_val == "لا ينطبق":
            st_html = f'<span class="chk-status-pill chk-status-na">{_esc(t("لا ينطبق"))}</span>'
        else:
            st_html = f'<span class="chk-status-pill chk-status-empty">{_esc(t("غير مقيّم"))}</span>'

        if act_val:
            act_cls = "chk-action-pill" if st_val == "غير مطابق" else "chk-doc-pill"
            act_html = f'<span class="{act_cls}" dir="ltr">{_esc(act_val)}</span>'
        else:
            act_html = '<span class="chk-action-empty">—</span>'

        rows_html.append(
            f"<tr{row_cls}>"
            f'<td class="chk-col-index"><span class="chk-row-num">{idx_val}</span></td>'
            f'<td class="chk-col-doc">{doc_html}</td>'
            f'<td class="chk-col-item">{q_html}</td>'
            f'<td class="chk-col-evidence">{ev_html}</td>'
            f'<td class="chk-col-status">{st_html}</td>'
            f'<td class="chk-col-action">{act_html}</td>'
            f"</tr>"
        )

    table_html = (
        '<div class="chk-table-wrap">'
        f'  <table class="chk-table" aria-label="{_esc(t("قائمة بنود المراجعة القياسية"))}">'
        "    <thead>"
        "      <tr>"
        f'        <th class="chk-col-index">{_esc(t("م"))}</th>'
        f'        <th class="chk-col-doc">{_esc(t("كود الوثيقة"))}</th>'
        f'        <th class="chk-col-item">{_esc(t("بند المراجعة"))}</th>'
        f'        <th class="chk-col-evidence">{_esc(t("ما تم التحقق منه (الدلائل)"))}</th>'
        f'        <th class="chk-col-status">{_esc(t("الحالة"))}</th>'
        f'        <th class="chk-col-action">{_esc(t("رقم الإجراء"))}<span class="chk-th-sub">{_esc(t("(إلزامي لغير المطابق)"))}</span></th>'
        "      </tr>"
        "    </thead>"
        f'    <tbody>{"".join(rows_html)}</tbody>'
        "  </table>"
        "</div>"
    )
    st.html(table_html)


_OK_STATUS_TOKENS = (
    "مطابق", "تم التنفيذ والإغلاق", "تم التنفيذ", "نشط", "مغلق", "معتمدة", "معتمد",
    "compliant", "closed", "active", "approved", "completed",
)
_NC_STATUS_TOKENS = (
    "غير مطابق", "متأخر", "معطل", "موقوف", "مؤجل", "مرفوض", "مفتوح",
    "non-compliant", "overdue", "disabled", "inactive", "rejected", "open",
)
_INFO_STATUS_TOKENS = (
    "مجدول", "قيد التنفيذ", "قيد المراجعة", "مسودة",
    "scheduled", "in progress", "draft", "pending",
)
_NA_STATUS_TOKENS = ("لا ينطبق", "n/a", "not applicable")


def _classify_status_badge(raw_val: str) -> str:
    """تصنيف نص الحالة لاختيار لون الكبسولة المؤسسية المناسبة."""
    s = str(raw_val or "").strip()
    sl = s.lower()
    if any(tok in s or tok in sl for tok in _NC_STATUS_TOKENS):
        return "chk-status-nc"
    if any(tok in s or tok in sl for tok in _NA_STATUS_TOKENS):
        return "chk-status-na"
    if any(tok in s or tok in sl for tok in _OK_STATUS_TOKENS):
        return "chk-status-ok"
    if any(tok in s or tok in sl for tok in _INFO_STATUS_TOKENS):
        return "chk-status-info"
    return "chk-status-empty"


def render_table_pagination(
    df,
    key_prefix: str,
    default_page_size: int = 25,
    size_options: tuple[int, ...] = (25, 50, 100),
):
    """ترقيم صفحات موحّد للجداول الكبيرة مع الحفاظ على سرعة المتصفح وتكامل البحث والتصدير."""
    total_rows = len(df)
    if total_rows == 0:
        return df, 0, 0, 1, 1

    ps_key = f"{key_prefix}_page_size"
    pg_key = f"{key_prefix}_page_num"
    if st.session_state.get(ps_key) not in size_options:
        st.session_state[ps_key] = default_page_size if default_page_size in size_options else size_options[0]

    page_size = int(st.session_state[ps_key])
    total_pages = max(1, math.ceil(total_rows / page_size))
    curr_page = int(st.session_state.get(pg_key, 1) or 1)
    curr_page = min(max(1, curr_page), total_pages)
    st.session_state[pg_key] = curr_page

    start_idx = (curr_page - 1) * page_size
    end_idx = min(start_idx + page_size, total_rows)

    p_c1, p_c2, p_c3, p_c4 = st.columns([2.4, 0.9, 0.7, 0.7], vertical_alignment="center")
    with p_c1:
        info_txt = t_fmt(
            f"عرض السجلات <strong>{start_idx + 1} – {end_idx}</strong> من أصل <strong>{total_rows}</strong> "
            f"(صفحة <strong>{curr_page}</strong> من <strong>{total_pages}</strong>)",
            f"Showing <strong>{start_idx + 1} – {end_idx}</strong> of <strong>{total_rows}</strong> records "
            f"(Page <strong>{curr_page}</strong> of <strong>{total_pages}</strong>)",
        )
        st.html(f'<div class="ent-pager-bar"><span>{info_txt}</span></div>')
    with p_c2:
        st.selectbox(
            t("حجم الصفحة"),
            options=list(size_options),
            key=ps_key,
            label_visibility="collapsed",
        )
    with p_c3:
        if st.button(t("◀ السابق"), key=f"{key_prefix}_prev", disabled=(curr_page <= 1), width="stretch"):
            st.session_state[pg_key] = max(1, curr_page - 1)
            st.rerun()
    with p_c4:
        if st.button(t("التالي ▶"), key=f"{key_prefix}_next", disabled=(curr_page >= total_pages), width="stretch"):
            st.session_state[pg_key] = min(total_pages, curr_page + 1)
            st.rerun()

    return df.iloc[start_idx:end_idx], start_idx, total_rows, curr_page, total_pages


def render_enterprise_html_table(
    df,
    columns: list[dict],
    *,
    row_danger_fn=None,
    aria_label: str = "",
    empty_message: str = "",
):
    """عرض أي جدول في النظام بتصميم Stitch المفرود والآمن مع دعم الثنائي الاتجاه وكبسولات الحالة."""
    if df is None or df.empty:
        msg = empty_message or t("لا توجد بيانات مطابقة للعرض حالياً.")
        st.info(msg)
        return

    ths = []
    for col in columns:
        cls_attr = ' class="ent-cell-c"' if col.get("align") == "center" else ""
        min_w = col.get("min_width")
        style_attr = f' style="min-width:{_esc(min_w)};"' if min_w else ""
        ths.append(f"<th{cls_attr}{style_attr}>{_esc(col['label'])}</th>")

    rows_html = []
    for _, r in df.iterrows():
        is_danger = bool(row_danger_fn(r)) if callable(row_danger_fn) else False
        tds = []
        for col in columns:
            raw = r.get(col["key"], "")
            s_val = "" if raw is None else str(raw).strip()
            if s_val in ("None", "nan", "NaT"):
                s_val = ""
            if col.get("translate") and s_val:
                s_val = t(s_val)

            kind = col.get("kind", "text")
            td_cls = ' class="ent-cell-c"' if col.get("align") == "center" else ""
            min_w = col.get("min_width")
            td_style = f' style="min-width:{_esc(min_w)};"' if min_w else ""

            if not s_val or s_val == "—":
                cell_inner = '<span class="chk-action-empty">—</span>'
            elif kind == "index":
                cell_inner = f'<span class="chk-row-num">{_esc(s_val)}</span>'
            elif kind == "code":
                cell_inner = f'<span class="chk-doc-pill" dir="ltr">{_esc(s_val)}</span>'
            elif kind == "date":
                cell_inner = f'<span class="chk-ltr" dir="ltr">{_esc(s_val)}</span>'
            elif kind == "hash":
                cell_inner = f'<span class="chk-status-pill chk-status-ok" dir="ltr">{_esc(s_val)}</span>'
            elif kind == "status":
                st_cls = _classify_status_badge(s_val)
                if st_cls == "chk-status-nc":
                    is_danger = True
                cell_inner = f'<span class="chk-status-pill {st_cls}">{_esc(s_val)}</span>'
            elif kind == "strong":
                cell_inner = f"<strong>{_format_bidi_text(s_val)}</strong>"
            else:
                cell_inner = _format_bidi_text(s_val)

            tds.append(f"<td{td_cls}{td_style}>{cell_inner}</td>")

        tr_cls = ' class="chk-row-nc"' if is_danger else ""
        rows_html.append(f"<tr{tr_cls}>{''.join(tds)}</tr>")

    tbl_label = aria_label or t("جدول بيانات النظام")
    table_html = (
        '<div class="chk-table-wrap">'
        f'  <table class="chk-table ent-table" aria-label="{_esc(tbl_label)}">'
        f"    <thead><tr>{''.join(ths)}</tr></thead>"
        f'    <tbody>{"".join(rows_html)}</tbody>'
        "  </table>"
        "</div>"
    )
    st.html(table_html)


_TAB_SVG_ICONS = {
    "لوحة المؤشرات التنفيذية": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="black" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/></svg>',
    "خطة توزيع المراجعين": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="black" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
    "التنفيذ والتوقيع والـ CAPA": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="black" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 11 12 14 22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/></svg>',
    "تأهيل المراجعين والشهادات": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="black" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="6"/><path d="M15.477 12.89 17 22l-5-3-5 3 1.523-9.11"/></svg>',
    "النماذج الرسمية A4": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="black" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>',
    "البيانات المرجعية والأرشيف": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="black" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"/><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/></svg>',
    "الصلاحيات وسجل التدقيق": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="black" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>',
}


def get_nav_icons_css(nav_options: list[str]) -> str:
    """توليد قواعد CSS لإضافة أيقونة SVG متناسقة لكل تبويب حسب قائمة التبويبات الفعلية للمستخدم."""
    rules = [
        """div.st-key-main_nav_bar label[data-testid="stRadioOption"] p::before,
div.st-key-main_nav_bar div[role="radiogroup"] > label p::before {
    content: "";
    display: inline-block;
    width: 16px;
    height: 16px;
    flex-shrink: 0;
    background-color: currentColor;
    -webkit-mask-size: contain;
    mask-size: contain;
    -webkit-mask-repeat: no-repeat;
    mask-repeat: no-repeat;
    -webkit-mask-position: center;
    mask-position: center;
}"""
    ]
    for idx, label in enumerate(nav_options, start=1):
        svg_raw = _TAB_SVG_ICONS.get(label)
        if not svg_raw:
            continue
        uri = f'url("data:image/svg+xml;utf8,{quote(svg_raw)}")'
        rules.append(
            f"""div.st-key-main_nav_bar div[data-testid="stRadioGroup"] > div:nth-child({idx}) label[data-testid="stRadioOption"] p::before,
div.st-key-main_nav_bar div[role="radiogroup"] > label:nth-child({idx}) p::before {{
    -webkit-mask-image: {uri};
    mask-image: {uri};
}}"""
        )
    return "<style>\n" + "\n".join(rules) + "\n</style>"
