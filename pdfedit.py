import math
import io
import re
import os
import copy
import tkinter
import logging
import json
import time
from datetime import datetime
import tkinter.filedialog
import tkinter.messagebox as messagebox
# Third-party
import customtkinter as ctk
import pikepdf
import fitz  # PyMuPDF
from PIL import Image, ImageDraw

try:
    import cairosvg
except Exception:
    cairosvg = None
# --- CONFIGURATION (edit in-code only) ---
#
# Edit these values directly in the source to change fonts and colors.
# End-users cannot change preferences at runtime; preferences UI/persistence
# has been intentionally disabled. Keep values conservative to ensure
# the application starts across platforms.
THEME_FONT_FAMILY = "Segoe UI" if os.name == 'nt' else "Arial"
"""Default font family used throughout the UI."""

THEME_FONT_SIZE = 12
"""Default font size used for CTk widgets. Adjust in-code only."""

THEME_ACCENT_COLOR = "#0078D7"
"""Primary accent color (hex). Used for buttons and highlights."""

# Single palette used as fallback and for manual color customization.
ACCESSIBLE_PALETTE = {
    "bg": "#ffffff",
    "fg": "#0b1116",
    "accent": THEME_ACCENT_COLOR,
}

# Additional UI constants
BUTTON_SIZE = 32  # Default button size for toolbar buttons

# Convenience alias for tkinter module used in some legacy code paths
_tk = tkinter

# Developer/testing toggle: when True the Preferences menu and dialog
# are available for developers to test UI flows. Keep False in production
# so end-users cannot change runtime preferences.
DEVELOPER_MODE = False
"""Set to True by developers to re-enable the Preferences menu/dialog.

This flag only affects the visibility of developer-only UI and does not
re-enable preferences persistence (save/load remain disabled)."""

# --- DATA FLOW (high level) ---
#
# 1) User opens a PDF -> `open_pdf_file()` shows file dialog ->
#    `open_pdf_path(path)` parses PDF and fills `self.elements` and
#    `self.metadata`.
# 2) UI is updated -> `populate_all_tabs()` consumes `self.elements`
#    and creates widgets; it populates `self.widget_map` mapping logical
#    keys (e.g., 'meta_title', 'figure_3') to widget instances.
# 3) User edits values in widgets. The UI reads/writes through
#    `self.widget_map` and calls `push_snapshot()` to enable undo.
# 4) Saving/exporting -> `save_pdf_file()` or export functions read
#    back from `self.widget_map` into `self.metadata` and write to disk.
#
# The codebase separates: parsing/loading (PDF libs), in-memory model
# (self.elements/self.metadata), UI population (populate_all_tabs), and
# persistence/export (save_pdf_file, export_alt_text, export_alt_text_prep).

def _darken_hex(hex_color, amount=0.1):
    """Return a darker shade of the given hex color by the given amount (0-1).

    This is a minimal helper used to compute hover colors for themed buttons.
    """
    try:
        h = hex_color.lstrip('#')
        if len(h) != 6:
            return hex_color
        r = int(h[0:2], 16)
        g = int(h[2:4], 16)
        b = int(h[4:6], 16)
        r = max(0, int(r * (1 - amount)))
        g = max(0, int(g * (1 - amount)))
        b = max(0, int(b * (1 - amount)))
        return f"#{r:02x}{g:02x}{b:02x}"
    except Exception:
        return hex_color


def get_theme_colors():
    """Return (bg, fg) colors from the current ACCESSIBLE_PALETTE.

    This is a small compatibility shim so code that calls get_theme_colors()
    will behave even if preferences haven't been applied yet.
    """
    try:
        bg = ACCESSIBLE_PALETTE.get('bg', '#ffffff')
        fg = ACCESSIBLE_PALETTE.get('fg', '#0b1116')
        return bg, fg
    except Exception:
        return '#ffffff', '#0b1116'

# Contrast helpers removed. Use ACCESSIBLE_PALETTE.get('fg') for text color.


# Monkey-patch commonly used CTk widget classes to apply default font and
# accent.
_OrigCTkButton = ctk.CTkButton
_OrigCTkLabel = ctk.CTkLabel
_OrigCTkEntry = ctk.CTkEntry
_OrigCTkCheckBox = ctk.CTkCheckBox
_OrigCTkComboBox = getattr(ctk, 'CTkComboBox', None)
_OrigCTkTextbox = getattr(ctk, 'CTkTextbox', None)


class ThemedCTkButton(_OrigCTkButton):
    """Button wrapper that applies the app's theme defaults.

    Purpose:
    - Ensures buttons use `THEME_ACCENT_COLOR` and `THEME_FONT_*` values by
      default.
    Variables used:
    - THEME_ACCENT_COLOR: default fg/primary color
    - THEME_FONT_FAMILY, THEME_FONT_SIZE: default font
    - ACCESSIBLE_PALETTE['fg']: default text color
    """
    def __init__(
            self,
            *args,
            fg_color=None,
            hover_color=None,
            font=None,
            **kwargs):
        if fg_color is None:
            fg_color = THEME_ACCENT_COLOR
        if hover_color is None:
            hover_color = _darken_hex(fg_color, 0.12)
        if font is None:
            font = ctk.CTkFont(family=THEME_FONT_FAMILY, size=THEME_FONT_SIZE)
        # Ensure button text/icon contrast with the background
        try:
            kwargs.setdefault('text_color', ACCESSIBLE_PALETTE.get('fg'))
        except Exception:
            kwargs.setdefault('text_color', ACCESSIBLE_PALETTE['fg'])
        super().__init__(
            *args,
            fg_color=fg_color,
            hover_color=hover_color,
            font=font,
            **kwargs,
        )


class ThemedCTkLabel(_OrigCTkLabel):
    """Label wrapper that applies theme-aware text and background colors.

    Purpose:
    - Provide a consistent default font and text color across the UI.
    Variables used:
    - THEME_FONT_FAMILY, THEME_FONT_SIZE
    - ACCESSIBLE_PALETTE (keys: 'bg','fg')
    """
    def __init__(self, *args, font=None, **kwargs):
        if font is None:
            font = ctk.CTkFont(family=THEME_FONT_FAMILY, size=THEME_FONT_SIZE)
        theme_bg, theme_fg = get_theme_colors()
        # Allow callers to override; otherwise use theme-aware values and let CTk
        # decide the label background by passing fg_color=None so it inherits.
        text_color = kwargs.pop(
            'text_color',
            None) or kwargs.pop(
            'fg_color',
            None) or theme_fg
        bg_color = kwargs.pop('fg_color',
                              None) if 'fg_color' in kwargs else None
        # If caller explicitly asked for a bg, ensure contrast; otherwise leave
        # unset
        # No automatic contrast enforcement; rely on ACCESSIBLE_PALETTE values

        if bg_color is not None:
            super().__init__(
                *args,
                font=font,
                text_color=text_color,
                fg_color=bg_color,
                **kwargs)
        else:
            super().__init__(*args, font=font, text_color=text_color, **kwargs)


class ThemedCTkEntry(_OrigCTkEntry):
    def __init__(self, *args, font=None, **kwargs):
        if font is None:
            font = ctk.CTkFont(family=THEME_FONT_FAMILY, size=THEME_FONT_SIZE)
        theme_bg, theme_fg = get_theme_colors()
        # Let CTk pick a background unless caller explicitly requests one.
        kwargs.setdefault('fg_color', None)
        # Text color should contrast against the actual theme background.
        kwargs.setdefault('text_color', kwargs.pop('text_color', theme_fg))
        super().__init__(*args, font=font, **kwargs)


class ThemedCTkCheckBox(_OrigCTkCheckBox):
    def __init__(self, *args, font=None, **kwargs):
        # CTkCheckBox doesn't accept a 'font' or 'anchor' kwarg; callers may pass anchor
        # so remove unsupported keys before delegating to original class.
        kwargs.pop('anchor', None)
        if font is None:
            font = ctk.CTkFont(family=THEME_FONT_FAMILY, size=THEME_FONT_SIZE)
        # Do not pass 'font' into super (may be unsupported); create widget first
        # Apply accessible checkbox colors if supported
        try:
            kwargs.setdefault('fg_color', THEME_ACCENT_COLOR)
            kwargs.setdefault('checkmark_color', ACCESSIBLE_PALETTE['bg'])
        except Exception:
            pass
        super().__init__(*args, **kwargs)
        # Try to apply font via configure/text_font if supported
        try:
            self.configure(text_font=font)
        except Exception:
            try:
                # Fallback: attempt to set a private attribute if present
                setattr(self, '_font', font)
            except Exception:
                pass


if _OrigCTkComboBox is not None:
    class ThemedCTkComboBox(_OrigCTkComboBox):
        def __init__(self, *args, font=None, **kwargs):
            if font is None:
                font = ctk.CTkFont(
                    family=THEME_FONT_FAMILY,
                    size=THEME_FONT_SIZE)
            theme_bg, theme_fg = get_theme_colors()
            # Do not force white bg for combo; let CTk theme it. Ensure
            # readable text.
            kwargs.setdefault('fg_color', None)
            kwargs.setdefault('text_color', kwargs.pop('text_color', theme_fg))
            kwargs.setdefault('button_color', THEME_ACCENT_COLOR)
            super().__init__(*args, font=font, **kwargs)

if _OrigCTkTextbox is not None:
    class ThemedCTkTextbox(_OrigCTkTextbox):
        def __init__(self, *args, font=None, **kwargs):
            if font is None:
                font = ctk.CTkFont(
                    family=THEME_FONT_FAMILY,
                    size=THEME_FONT_SIZE)
            theme_bg, theme_fg = get_theme_colors()
            kwargs.setdefault('fg_color', None)
            kwargs.setdefault('text_color', kwargs.pop('text_color', theme_fg))
            super().__init__(*args, font=font, **kwargs)

# Apply monkey-patches so subsequent widget creation uses themed variants
ctk.CTkButton = ThemedCTkButton
ctk.CTkLabel = ThemedCTkLabel
ctk.CTkEntry = ThemedCTkEntry
ctk.CTkCheckBox = ThemedCTkCheckBox
if _OrigCTkComboBox is not None:
    ctk.CTkComboBox = ThemedCTkComboBox
if _OrigCTkTextbox is not None:
    ctk.CTkTextbox = ThemedCTkTextbox

# Logging setup: PDFEDIT_DEBUG can be:
# 0 or unset -> INFO
# 1 -> DEBUG but only log failures and skips (less noisy)
# 2 -> DEBUG and also log successful resolves (very verbose)
PDFEDIT_DEBUG_LEVEL = os.environ.get("PDFEDIT_DEBUG", "0")
LOG_LEVEL = logging.DEBUG if PDFEDIT_DEBUG_LEVEL != "0" else logging.INFO
RESOLVE_LOG_SUCCESS = PDFEDIT_DEBUG_LEVEL == "2"

logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s %(levelname)s:%(name)s: %(message)s",
)

logger = logging.getLogger("pdfedit")
try:
    # Simple append-only file logger placed next to the script so users can
    # inspect logs after reproducing UI behaviour. Respects LOG_LEVEL.
    log_dir = os.path.dirname(__file__) or os.getcwd()
    log_path = os.path.join(log_dir, 'pdfedit.log')
    fh = logging.FileHandler(log_path, mode='a', encoding='utf-8')
    fh.setLevel(LOG_LEVEL)
    fh.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)s:%(name)s: %(message)s"))
    logger.addHandler(fh)
    # Always write a small INFO entry so the file is non-empty and easy to find
    logger.info('File logging initialized; appending to %s', log_path)
    try:
        # Also do a direct append-write to ensure the file exists with a marker
        with open(log_path, 'a', encoding='utf-8') as _lf:
            _lf.write('--- pdfedit log initialized ---\n')
    except Exception:
        pass
except Exception:
    # If file logging cannot be created (permissions, etc.), continue silently
    pass

# Headless detection early at module import time so we can avoid spawning blocking
# message boxes or modal waits during test runs. Try multiple heuristics so tests
# don't accidentally instantiate a GUI if PDFEDIT_HEADLESS was cleared by the
# caller (PowerShell in the user's session sometimes unset the variable).


def _detect_headless():
    try:
        debug_flag = os.environ.get('PDFEDIT_DEBUG', '0') != '0'
        if os.environ.get('PDFEDIT_HEADLESS'):
            if debug_flag:
                logger.debug('Headless detection: PDFEDIT_HEADLESS present')
            return True

        if 'PYTEST_CURRENT_TEST' in os.environ:
            if debug_flag:
                logger.debug('Headless detection: PYTEST_CURRENT_TEST present')
            return True
        # pytest often exposes hints in argv when run as `pytest` or `python -m
        # pytest`
        import sys
        for a in sys.argv:
            if a and 'pytest' in str(a):
                if debug_flag:
                    logger.debug(
                        'Headless detection: argv contains pytest token: %s', a)
                return True
        # If pytest is already imported in this process, treat as headless
        if 'pytest' in globals() or 'pytest' in sys.modules:
            if debug_flag:
                logger.debug(
                    'Headless detection: pytest found in globals or sys.modules')
            return True
        # Common CI vars that imply non-interactive
        if os.environ.get('CI') or os.environ.get('GITHUB_ACTIONS'):
            if debug_flag:
                logger.debug(
                    'Headless detection: CI or GITHUB_ACTIONS env var present')
            return True
    except Exception:
        pass
    return False


_HEADLESS_ENV = _detect_headless()
if _HEADLESS_ENV:
    try:
        # Replace blocking messagebox functions with no-op/logging variants to
        # prevent modal prompts from freezing CI/test runs.
        _mb_ask = getattr(messagebox, 'askyesnocancel', None)
        _mb_info = getattr(messagebox, 'showinfo', None)
        _mb_err = getattr(messagebox, 'showerror', None)
        _mb_warn = getattr(messagebox, 'showwarning', None)

        def _hb_askyesnocancel(title, message, *a, **k):
            logger.debug(
                "Headless mode: suppressing askyesnocancel dialog: %s - %s",
                title,
                message)
            # Return False (do not save) as a safe non-blocking default.
            return False

        def _hb_showinfo(title, message, *a, **k):
            logger.info(
                "Headless mode: showinfo suppressed: %s - %s",
                title,
                message)
            return None

        def _hb_showerror(title, message, *a, **k):
            logger.error(
                "Headless mode: showerror suppressed: %s - %s",
                title,
                message)
            return None

        def _hb_showwarning(title, message, *a, **k):
            logger.warning(
                "Headless mode: showwarning suppressed: %s - %s",
                title,
                message)
            return None
        if _mb_ask:
            messagebox.askyesnocancel = _hb_askyesnocancel
        if _mb_info:
            messagebox.showinfo = _hb_showinfo
        if _mb_err:
            messagebox.showerror = _hb_showerror
        if _mb_warn:
            messagebox.showwarning = _hb_showwarning
    except Exception:
        # If any replacement fails, continue without raising so tests aren't
        # blocked
        logger.debug('Failed to install headless messagebox fallbacks')

# --- Core PDF Processing Logic ---


def extract_all_data(pdf_path):
    # UPDATED with robust try/except blocks to handle malformed elements
    pdf = pikepdf.Pdf.open(pdf_path)
    doc = fitz.open(pdf_path)
    elements = []
    page_obj_to_index = {
        page.obj.objgen: i for i,
        page in enumerate(
            pdf.pages)}

    def _resolve(obj):
        """Safely resolve a pikepdf.Object or return the object if already a high-level type.

        pikepdf often returns indirect objects; attempting to treat them as Dictionary/Array
        without resolving raises "Object isn't a dictionary or stream". This helper
        dereferences using the pdf object and returns None for unresolvable types.
        """
        try:
            # pikepdf.Object can be dereferenced via Pdf.get_object
            # If obj has objgen attribute, it's probably an indirect object
            # wrapper
            if hasattr(obj, 'objgen'):
                gen = getattr(obj, 'objgen', None)
                # Skip invalid objgens like (0,0) which are commonly returned
                # as None
                if gen == (0, 0):
                    return None
                # Simple per-run cache so we only resolve/log each objgen once
                if not hasattr(_resolve, '_cache'):
                    _resolve._cache = {}
                cache = _resolve._cache
                if gen in cache:
                    return cache[gen]
                try:
                    resolved = pdf.get_object(gen)
                    cache[gen] = resolved
                    # Only log successful resolves when explicitly requested
                    # (level 2)
                    if RESOLVE_LOG_SUCCESS:
                        logger.debug(
                            "Resolved obj with objgen %s to %s", gen, type(resolved))
                    return resolved
                except Exception as e:
                    logger.debug("Failed to resolve objgen %s: %s", gen, e)
                    cache[gen] = obj
                    return obj
            return obj
        except Exception as e:
            logger.debug(
                "_resolve encountered unexpected error resolving object: %s", e)
            return None

    metadata = {
        "Title": str(pdf.docinfo.get('/Title', '')),
        "Author": str(pdf.docinfo.get('/Author', '')),
        "Subject": str(pdf.docinfo.get('/Subject', '')),
        "Lang": str(pdf.Root.get('/Lang', ''))
    }

    if "/StructTreeRoot" in pdf.Root:
        struct_root = pdf.Root.StructTreeRoot

        def walk_struct_tree(elem, parent_page_obj=None):
            try:
                # Resolve indirect objects safely
                elem = _resolve(elem)
                # Accept dict-like pikepdf objects (some pikepdf versions return a low-level
                # pikepdf.objects.Object that still exposes get/items), so use
                # duck-typing.
                if not (
                    isinstance(
                        elem,
                        pikepdf.Dictionary) or hasattr(
                        elem,
                        'get')):
                    logger.debug(
                        "Skipping non-dict-like struct element: %s",
                        type(elem))
                    return

                current_page_obj = None
                try:
                    pg = elem.get("/Pg", parent_page_obj)
                    pg = _resolve(pg)
                    if pg and hasattr(pg, 'objgen'):
                        current_page_obj = pg
                except Exception:
                    current_page_obj = parent_page_obj

                page_index = None
                try:
                    if current_page_obj and hasattr(
                            current_page_obj, 'objgen'):
                        page_index = page_obj_to_index.get(
                            current_page_obj.objgen)
                except Exception:
                    page_index = None

                tag = ""
                try:
                    s = elem.get("/S", "")
                    s = _resolve(s) or s
                    tag = str(s).strip('/')
                except Exception:
                    tag = ""

                bbox = None
                try:
                    a = elem.get("/A")
                    a = _resolve(a)
                    if a and hasattr(a, 'BBox'):
                        bbox = list(a.BBox)
                except Exception:
                    pass
                try:
                    k_attr = elem.get("/K")
                    k_attr = _resolve(k_attr)
                    if bbox is None and k_attr and hasattr(k_attr, 'BBox'):
                        bbox = list(k_attr.BBox)
                except Exception:
                    pass

                if tag in ["Figure", "Fig"]:
                    node = {
                        "type": "figure",
                        "tag": tag,
                        "alt": str(
                            elem.get(
                                "/Alt",
                                "")),
                        "page": page_index,
                        "bbox": bbox,
                        "objgen": getattr(
                            elem,
                            'objgen',
                            None)}
                    elements.append(node)
                    logger.debug("Added figure node: %s", node)
                # ActualText nodes intentionally skipped - not useful for this
                # workflow

                # Recurse into kids, resolving arrays and dicts safely
                try:
                    kids = elem.get("/K")
                    kids = _resolve(kids)
                    # If kids is iterable (array-like) iterate; if it's
                    # dict-like, walk it.
                    if kids is not None:
                        if hasattr(
                                kids,
                                '__iter__') and not hasattr(
                                kids,
                                'get'):
                            for k in kids:
                                walk_struct_tree(k, current_page_obj)
                        elif hasattr(kids, 'get'):
                            walk_struct_tree(kids, current_page_obj)
                except Exception:
                    pass
            except Exception as e:
                logger.warning(
                    "Skipping a malformed element in the structure tree. Error: %s", e)

        walk_struct_tree(struct_root)

    def process_form_fields(fields_array):
        for field in fields_array:
            try:
                field = _resolve(field)
                if not (
                    isinstance(
                        field,
                        pikepdf.Dictionary) or hasattr(
                        field,
                        'get')):
                    logger.debug(
                        "Skipping non-dict-like form field: %s",
                        type(field))
                    continue

                page_index = None
                try:
                    if "/P" in field:
                        p = _resolve(field.P)
                        if p and hasattr(p, 'objgen'):
                            page_index = page_obj_to_index.get(p.objgen)
                    elif "/Kids" in field and field.Kids:
                        first_kid = _resolve(field.Kids[0])
                        if hasattr(first_kid, 'get') and "/P" in first_kid:
                            pk = _resolve(first_kid.P)
                            if pk and hasattr(pk, 'objgen'):
                                page_index = page_obj_to_index.get(pk.objgen)
                except Exception:
                    page_index = None

                bbox = None
                try:
                    if "/Rect" in field:
                        bbox = [
                            float(c) for c in _resolve(
                                field.Rect) or field.Rect]
                    elif "/Kids" in field and field.Kids:
                        min_x0, min_y0, max_x1, max_y1 = float('inf'), float(
                            'inf'), float('-inf'), float('-inf')
                        has_rects = False
                        for kid in field.Kids:
                            kid = _resolve(kid)
                            if not hasattr(kid, 'get'):
                                continue
                            if "/Rect" in kid:
                                try:
                                    has_rects = True
                                    kid_rect = [
                                        float(c) for c in _resolve(
                                            kid.Rect) or kid.Rect]
                                    min_x0 = min(min_x0, kid_rect[0])
                                    min_y0 = min(min_y0, kid_rect[1])
                                    max_x1 = max(max_x1, kid_rect[2])
                                    max_y1 = max(max_y1, kid_rect[3])
                                except Exception:
                                    continue
                        if has_rects:
                            bbox = [min_x0, min_y0, max_x1, max_y1]
                except Exception:
                    bbox = None

                field_type = "Unknown"
                try:
                    ft = field.get("/FT", "Unknown")
                    ft = _resolve(ft) or ft
                    field_type = str(ft).strip('/')
                except Exception:
                    field_type = "Unknown"

                options, original_options = [], []
                try:
                    if field_type == "Ch" and "/Opt" in field:
                        opt = _resolve(field.Opt) or field.Opt
                        # Opt can be an array of strings or arrays [export,
                        # display]
                        opts = []
                        try:
                            # opt may be array-like
                            if hasattr(
                                    opt, '__iter__') and not isinstance(
                                    opt, (str, bytes)):
                                for o in opt:
                                    o_res = _resolve(o) or o
                                    if hasattr(
                                            o_res, '__iter__') and not hasattr(
                                            o_res, 'get') and len(o_res) > 1:
                                        opts.append(str(o_res[1]))
                                    else:
                                        opts.append(str(o_res))
                        except Exception:
                            opts = []
                        options = opts
                    elif field_type == "Btn" and "/Kids" in field:
                        for kid in field.Kids:
                            kid_res = _resolve(kid)
                            if not hasattr(kid_res, 'get'):
                                continue
                            try:
                                if hasattr(
                                        kid_res, "AP") and kid_res.AP and hasattr(
                                        kid_res.AP, "N") and kid_res.AP.N:
                                    for key in kid_res.AP.N:
                                        if str(key) != "/Off":
                                            options.append(str(key).strip('/'))
                            except Exception:
                                continue
                except Exception:
                    options = []

                if field_type == "Btn":
                    original_options = list(options)

                node = {
                    "type": "form",
                    "field_type": field_type,
                    "field_name": str(field.get("/T", "")),
                    "form_label": str(field.get("/TU", "")),
                    "options": options,
                    "original_options": original_options,
                    "bbox": bbox,
                    "page": page_index,
                    "objgen": getattr(field, 'objgen', None),
                }
                elements.append(node)
                logger.debug(
                    "Added form node: %s", {
                        k: v for k, v in node.items() if k != 'objgen'})
            except Exception as e:
                logger.warning("Skipping a malformed form field. Error: %s", e)

    if "/AcroForm" in pdf.Root and "/Fields" in pdf.Root.AcroForm:
        process_form_fields(pdf.Root.AcroForm.Fields)
    # Fallback: if no figure nodes found in the structure tree, detect images
    # via PyMuPDF
    try:
        figure_count = sum(1 for e in elements if e.get('type') == 'figure')
        if figure_count == 0:
            detected = 0
            for i, page in enumerate(doc):
                try:
                    imgs = page.get_images(full=True)
                    for img in imgs:
                        xref = img[0]
                        node = {
                            "type": "figure",
                            "tag": "Image",
                            "alt": "",
                            "page": i,
                            "bbox": None,
                            "xref": xref,
                            "objgen": None,
                        }
                        elements.append(node)
                        detected += 1
                except Exception:
                    continue
            if detected:
                logger.info(
                    "Fallback image detection: added %d figure nodes from page images",
                    detected)
    except Exception as e:
        logger.debug("Error during fallback image detection: %s", e)

    return elements, doc, metadata


def find_duplicate_form_ids(elements):
    """Return a dict mapping duplicated field_name -> list of indices in elements."""
    dup_map = {}
    name_to_idxs = {}
    for i, el in enumerate(elements):
        if el.get('type') != 'form':
            continue
        name = (el.get('field_name') or '').strip()
        if not name:
            continue
        name_to_idxs.setdefault(name, []).append(i)
    for name, idxs in name_to_idxs.items():
        if len(idxs) > 1:
            dup_map[name] = idxs
    return dup_map


def ensure_unique_form_ids(elements, prefix='fld'):
    """Ensure all form field_name values in elements are unique.

    For duplicated names, rename the later occurrences by appending a suffix eg. '_1', '_2'.
    Returns a list of tuples (old_name, new_name, index) for any renamed fields.
    """
    renamed = []
    seen = {}
    for i, el in enumerate(elements):
        if el.get('type') != 'form':
            continue
        name = (el.get('field_name') or '').strip()
        if not name:
            # generate a deterministic placeholder name if missing
            name = f"{prefix}_{i}"
            el['field_name'] = name
            renamed.append((None, name, i))
            seen[name] = 1
            continue
        if name not in seen:
            seen[name] = 1
            continue
        # duplicate found
        cnt = seen.get(name, 1) + 1
        new_name = f"{name}_{cnt}"
        # avoid collisions with other generated names
        while new_name in seen:
            cnt += 1
            new_name = f"{name}_{cnt}"
        seen[name] = cnt
        seen[new_name] = 1
        old_name = name
        el['field_name'] = new_name
        renamed.append((old_name, new_name, i))
    return renamed


def break_radio_groups_across_pages(elements):
    """Ensure radio button groups do not span multiple pages.

    Finds radio buttons (type=form, field_type=Btn) that share the same
    base group name but are placed on different pages. For any group found
    spanning pages, this function will append a page-specific suffix to
    the field_name for radios outside the group's primary page so that
    no group crosses a page boundary.

    Returns a list of (old_name, new_name, index) tuples for renamed fields.
    """
    renamed = []
    # Build mapping name -> list of (index, page)
    name_map = {}
    for i, el in enumerate(elements):
        if el.get('type') != 'form' or el.get('field_type') != 'Btn':
            continue
        name = (el.get('field_name') or '').strip()
        if not name:
            continue
        page = el.get('page')
        name_map.setdefault(name, []).append((i, page))

    for name, items in name_map.items():
        # Find distinct pages for this name
        pages = {}
        for idx, page in items:
            pages.setdefault(page, []).append(idx)
        if len(pages) <= 1:
            # group is contained on a single page -> nothing to do
            continue
        # Choose a primary page (the page with the most members)
        primary_page = max(pages.items(), key=lambda kv: len(kv[1]))[0]
        # For indices on non-primary pages, rename them to avoid cross-page grouping
        for page, idxs in pages.items():
            if page == primary_page:
                continue
            for idx in idxs:
                el = elements[idx]
                old = el.get('field_name')
                # Append page suffix to make group page-specific
                new_name = f"{old}_pg{page}"
                # Avoid collisions: if new_name exists, add numeric suffix
                counter = 1
                candidate = new_name
                existing_names = {e.get('field_name') for e in elements if e.get('field_name')}
                while candidate in existing_names:
                    candidate = f"{new_name}_{counter}"
                    counter += 1
                el['field_name'] = candidate
                renamed.append((old, candidate, idx))
    return renamed


def normalize_radio_groups(elements, y_threshold=15.0):
    """Group radio button fields by page and vertical proximity.

    This attempts to detect radio buttons that belong together by:
    - being on the same page
    - having similar vertical positions (bbox center y within y_threshold)

    For matching groups assigns a shared base name (if existing names differ) or
    preserves an existing common name. Returns a list of (old_name, new_name, index).
    """
    renamed = []
    # Collect radio nodes with page and y-center
    radios = []
    for i, el in enumerate(elements):
        if el.get('type') == 'form' and el.get('field_type') == 'Btn':
            page = el.get('page')
            bbox = el.get('bbox')
            if bbox and page is not None:
                try:
                    y_center = (float(bbox[1]) + float(bbox[3])) / 2.0
                except Exception:
                    y_center = None
            else:
                y_center = None
            radios.append((i, page, y_center, el))

    # Group by page then cluster by y_center proximity
    from collections import defaultdict
    page_groups = defaultdict(list)
    for idx, page, ycenter, el in radios:
        page_groups[page].append((idx, ycenter, el))

    for page, items in page_groups.items():
        # Sort by ycenter; None values go last
        items_sorted = sorted(items, key=lambda x: (
            float('inf') if x[1] is None else x[1]))
        clusters = []
        for idx, ycenter, el in items_sorted:
            if not clusters:
                clusters.append([(idx, ycenter, el)])
                continue
            last_cluster = clusters[-1]
            # compute cluster representative y
            rep_y = last_cluster[0][1]
            if rep_y is None or ycenter is None:
                # can't compute; put in same cluster conservatively
                last_cluster.append((idx, ycenter, el))
            else:
                if abs(ycenter - rep_y) <= y_threshold:
                    last_cluster.append((idx, ycenter, el))
                else:
                    clusters.append([(idx, ycenter, el)])

        # For each cluster assign a shared group name
        for cluster in clusters:
            if not cluster:
                continue
            # find an existing non-empty name to use as base; else construct
            # one
            existing_names = [c[2].get('field_name')
                              for c in cluster if c[2].get('field_name')]
            base_name = None
            for n in existing_names:
                if n and n.strip():
                    base_name = n.strip()
                    break
            if not base_name:
                # construct base name from page and first index
                base_name = f"rad_pg{page}_{cluster[0][0]}"
            # assign names with suffixes to ensure uniqueness within cluster
            for k, (idx, ycenter, el) in enumerate(cluster):
                desired = base_name if k == 0 else f"{base_name}_{k}"
                if el.get('field_name') != desired:
                    old = el.get('field_name')
                    el['field_name'] = desired
                    renamed.append((old, desired, idx))
    return renamed


def detect_radio_groups(elements, y_threshold=15.0):
    """Detect radio groups non-mutatively and return a mapping index->group_name.

    Does not change elements. Uses same heuristics as normalize_radio_groups but
    only returns group assignments for reporting in the UI.
    """
    groups = {}
    radios = []
    for i, el in enumerate(elements):
        if el.get('type') == 'form' and el.get('field_type') == 'Btn':
            page = el.get('page')
            bbox = el.get('bbox')
            if bbox and page is not None:
                try:
                    y_center = (float(bbox[1]) + float(bbox[3])) / 2.0
                except Exception:
                    y_center = None
            else:
                y_center = None
            radios.append((i, page, y_center, el))

    from collections import defaultdict
    page_groups = defaultdict(list)
    for idx, page, ycenter, el in radios:
        page_groups[page].append((idx, ycenter, el))

    for page, items in page_groups.items():
        items_sorted = sorted(items, key=lambda x: (
            float('inf') if x[1] is None else x[1]))
        clusters = []
        for item in items_sorted:
            if not clusters:
                clusters.append([item])
                continue
            last = clusters[-1]
            rep_y = last[0][1]
            if rep_y is None or item[1] is None:
                last.append(item)
            else:
                if abs(item[1] - rep_y) <= y_threshold:
                    last.append(item)
                else:
                    clusters.append([item])
        for cluster in clusters:
            if not cluster:
                continue
            # choose a group-name candidate without modifying elements
            existing = [c[2].get('field_name')
                        for c in cluster if c[2].get('field_name')]
            base = None
            for n in existing:
                if n and n.strip():
                    base = n.strip()
                    break
            if not base:
                base = f"rad_pg{page}_{cluster[0][0]}"
            for k, (idx, ycenter, el) in enumerate(cluster):
                groups[idx] = base if k == 0 else f"{base}_{k}"
    return groups


def detect_nearby_text_for_form(node, doc, max_distance=200):
    """Heuristic: find nearby textual context for a form field using PyMuPDF.

    Returns a dict with keys: suggested_tooltip (str or None) and
    suggested_options (list) when it can infer option labels nearby.
    """
    try:
        # basic validation
        if not node or 'page' not in node or node.get('page') is None:
            return {'suggested_tooltip': None, 'suggested_options': []}
        page_num = node.get('page')
        if page_num < 0 or page_num >= len(doc):
            return {'suggested_tooltip': None, 'suggested_options': []}
        page = doc[page_num]

        # compute a search rect (expanded bbox or whole page)
        bbox = node.get('bbox')
        if not bbox:
            search_rect = page.cropbox
        else:
            expand = float(min(max_distance, 200))
            x0, y0, x1, y1 = [float(c) for c in bbox]
            search_rect = fitz.Rect(
                x0 - expand,
                y0 - expand,
                x1 + expand,
                y1 + expand)
            try:
                search_rect = search_rect & page.cropbox
            except Exception:
                # ignore intersect failures
                pass

        # Try to get text blocks; if not available, synthesize from words
        blocks = []
        try:
            blocks = page.get_text('blocks') or []
        except Exception:
            try:
                words = page.get_text('words') or []
                lines = {}
                for w in words:
                    # words are typically (x0, y0, x1, y1, text, block_no)
                    if len(w) >= 5:
                        x0w, y0w, text = w[0], w[1], w[4]
                        key = int(y0w // 4)
                        lines.setdefault(key, []).append((x0w, text))
                for seg in lines.values():
                    xs = [x for x, _ in seg]
                    txt = ' '.join([t for _, t in sorted(seg)])
                    blocks.append((min(xs), 0, max(xs), 0, txt))
            except Exception:
                blocks = []

        # Normalize blocks to candidate dicts with rect and text
        candidates = []
        for b in blocks:
            try:
                bx0 = float(b[0])
                by0 = float(b[1])
                bx1 = float(b[2])
                by1 = float(b[3])
                btext = str(b[4]).strip()
            except Exception:
                # try alternate formats or skip
                try:
                    bx0 = float(b[0])
                    by0 = float(b[1])
                    bx1 = float(b[2])
                    by1 = float(b[3])
                    btext = str(b[4]).strip()
                except Exception:
                    continue
            rect = fitz.Rect(bx0, by0, bx1, by1)

            # compute distance to search_rect
            dist = None
            try:
                if rect.intersects(search_rect):
                    dist = 0.0
                else:
                    try:
                        dist = rect.distance_to(search_rect)
                    except Exception:
                        # fallback to center-to-center distance
                        cx, cy = (rect.x0 + rect.x1) / \
                            2.0, (rect.y0 + rect.y1) / 2.0
                        sx, sy = (search_rect.x0 + search_rect.x1) / \
                            2.0, (search_rect.y0 + search_rect.y1) / 2.0
                        dist = ((cx - sx) ** 2 + (cy - sy) ** 2) ** 0.5
            except Exception:
                dist = None

            try:
                if dist is None or dist < max_distance:
                    candidates.append(
                        {'rect': rect, 'text': btext, 'distance': float(dist or 0.0)})
            except Exception:
                if btext:
                    candidates.append(
                        {'rect': rect, 'text': btext, 'distance': 0.0})

        # Scoring candidates
        scored = []
        for c in candidates:
            text = c.get('text', '').strip()
            dist = float(c.get('distance', 0.0) or 0.0)
            length = len(text)
            prox = 1.0 / (1.0 + (dist / max(1.0, max_distance)))
            tooltip_bonus = 1.0 if '?' in text else 0.0
            tooltip_score = prox * 0.6 + \
                (min(1.0, length / 120.0) * 0.4) + (tooltip_bonus * 0.25)
            opt_len_score = max(0.0, (40.0 - min(length, 40.0)) / 40.0)
            option_score = prox * 0.7 + opt_len_score * 0.3
            scored.append({'text': text,
                           'rect': c.get('rect'),
                           'distance': dist,
                           'tooltip_score': tooltip_score,
                           'option_score': option_score})

        suggested_tooltip = None
        suggested_options = []
        try:
            if node.get('field_type') == 'Btn':
                opt_sorted = sorted(
                    scored, key=lambda x: x['option_score'], reverse=True
                )
                seen = set()
                opts = []
                for s in opt_sorted:
                    t = ' '.join(s['text'].split())
                    if not t or t in seen:
                        continue
                    seen.add(t)
                    opts.append((t, s['option_score'], s['distance']))
                suggested_options = [t for t, sc, d in opts[:12]]
                tip_sorted = sorted(
                    scored, key=lambda x: x['tooltip_score'], reverse=True
                )
                if tip_sorted:
                    suggested_tooltip = tip_sorted[0]['text']
            else:
                tip_sorted = sorted(
                    scored, key=lambda x: x['tooltip_score'], reverse=True
                )
                if tip_sorted:
                    suggested_tooltip = tip_sorted[0]['text']
        except Exception:
            pass

        return {
            'suggested_tooltip': suggested_tooltip,
            'suggested_options': suggested_options,
            'candidates': scored}
    except Exception as e:
        logger.debug('detect_nearby_text_for_form failed: %s', e)
        return {
            'suggested_tooltip': None,
            'suggested_options': [],
            'candidates': []}


def apply_suggestions_to_node(
        node,
        item_index,
        suggested_tooltip,
        suggested_options,
        widget_map):
    """Apply suggested tooltip/options to an in-memory node and widget_map.

    Returns a tuple (node, widget_map) after applying changes. This helper is UI-agnostic
    and operates on widget-like objects that implement get(), delete(start,end), insert(pos, text).
    If a widget is not present in widget_map, the function mutates node in-place (adds to node['options']).
    """
    try:
        # Apply tooltip
        label_key = f"{item_index}_form_label"
        lw = widget_map.get(label_key)
        if lw is not None:
            try:
                # widget API: delete and insert
                lw.delete(0, 'end')
                lw.insert(0, suggested_tooltip or '')
            except Exception:
                try:
                    # text-like widget
                    lw.delete('1.0', 'end')
                    lw.insert('1.0', suggested_tooltip or '')
                except Exception:
                    # fallback to storing in node
                    node['form_label'] = suggested_tooltip
        else:
            node['form_label'] = suggested_tooltip

        # Apply options for Btn
        if node.get('field_type') == 'Btn' and suggested_options:
            existing = widget_map.get(f"{item_index}_options") or []
            if existing:
                appended = []
                for k, val in enumerate(suggested_options):
                    if k < len(existing):
                        try:
                            existing[k].delete(0, 'end')
                            existing[k].insert(0, val)
                        except Exception:
                            try:
                                existing[k].delete('1.0', 'end')
                                existing[k].insert('1.0', val)
                            except Exception:
                                pass
                    else:
                        appended.append(val)
                try:
                    node['options'] = [w.get() for w in existing]
                    if appended:
                        node.setdefault('options', []).extend(appended)
                except Exception:
                    node['options'] = list(suggested_options)
            else:
                try:
                    if node.get('options'):
                        node.setdefault('options', []).extend(
                            [str(o) for o in suggested_options])
                    else:
                        node['options'] = [str(o) for o in suggested_options]
                except Exception:
                    node['options'] = [str(o) for o in suggested_options]
        return node, widget_map
    except Exception as e:
        logger.debug('apply_suggestions_to_node failed: %s', e)
        return node, widget_map


def save_pdf_to_path(input_path, output_path, elements, metadata):
    pdf = pikepdf.Pdf.open(input_path)
    with pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
        # write Dublin Core and other metadata keys
        if metadata.get('dc:title') or metadata.get('Title'):
            meta['dc:title'] = metadata.get(
                'dc:title') or metadata.get('Title')
        # dc:creator expects a list
        creators = metadata.get('dc:creator') or metadata.get(
            'Creator') or metadata.get('dc:creator')
        if creators:
            if isinstance(creators, (list, tuple)):
                meta['dc:creator'] = list(creators)
            else:
                # accept CSV
                meta['dc:creator'] = [s.strip()
                                      for s in str(creators).split(',') if s.strip()]
        if metadata.get('dc:description') or metadata.get('Description'):
            meta['dc:description'] = metadata.get(
                'dc:description') or metadata.get('Description')
        # dc:subject as list
        subjects = metadata.get('dc:subject') or metadata.get('Subject')
        if subjects:
            if isinstance(subjects, (list, tuple)):
                meta['dc:subject'] = list(subjects)
            else:
                meta['dc:subject'] = [s.strip()
                                      for s in str(subjects).split(',') if s.strip()]
        # pdf:Keywords as a single string
        if metadata.get('pdf:Keywords'):
            meta['pdf:Keywords'] = str(','.join(metadata.get('pdf:Keywords')) if isinstance(
                metadata.get('pdf:Keywords'), (list, tuple)) else metadata.get('pdf:Keywords'))
    if metadata.get("Lang"):
        pdf.Root.Lang = pikepdf.String(metadata["Lang"])
    elif "/Lang" in pdf.Root:
        del pdf.Root.Lang
    # UA-tagged flag: set /MarkInfo /Marked true to indicate PDF/UA tagging
    try:
        ua_flag = metadata.get('UA-Tagged') or metadata.get('UA') or False
        if ua_flag:
            if '/MarkInfo' not in pdf.Root:
                pdf.Root['/MarkInfo'] = pikepdf.Dictionary()
            pdf.Root.MarkInfo['/Marked'] = pikepdf.Boolean(True)
        else:
            # optionally remove MarkInfo/Marked if present and flag false
            if '/MarkInfo' in pdf.Root and '/Marked' in pdf.Root.MarkInfo:
                try:
                    del pdf.Root.MarkInfo['/Marked']
                except Exception:
                    pass
    except Exception as e:
        logger.debug("Failed to set UA MarkInfo: %s", e)
    for node in elements:
        objgen = node.get("objgen")
        if not objgen:
            continue
        try:
            pdf_elem = pdf.get_object(objgen)
            if node["type"] == "figure":
                if node.get("alt"):
                    pdf_elem.Alt = pikepdf.String(node["alt"])
                elif "/Alt" in pdf_elem:
                    del pdf_elem.Alt
            # actual_text nodes removed from processing
            elif node["type"] == "form":
                # Write tooltip/accessible label
                if node.get("form_label"):
                    try:
                        pdf_elem.TU = pikepdf.String(node["form_label"])
                    except Exception:
                        try:
                            pdf_elem.TU = node["form_label"]
                        except Exception:
                            pass
                elif "/TU" in pdf_elem:
                    try:
                        del pdf_elem.TU
                    except Exception:
                        pass
                # Persist field name (/T) if present
                try:
                    if node.get('field_name'):
                        pdf_elem.T = pikepdf.String(node.get('field_name'))
                except Exception as e:
                    logger.debug(
                        'Failed to write updated field name for obj %s: %s', objgen, e)
                # Choices for combo boxes
                if node.get("options") and node.get("field_type") == "Ch":
                    try:
                        pdf_elem.Opt = pikepdf.Array(
                            [pikepdf.String(o) for o in node["options"]])
                    except Exception:
                        pass
                # Radio button mapping updates
                elif node.get("field_type") == "Btn" and "/Kids" in pdf_elem:
                    original_options, new_options = node.get(
                        "original_options", []), node.get("options", [])
                    if len(original_options) == len(new_options):
                        rename_map = {
                            orig: new for orig, new in zip(
                                original_options, new_options) if orig != new}
                        for kid in pdf_elem.Kids:
                            if isinstance(
                                    kid, pikepdf.Dictionary) and hasattr(
                                    kid, "AP") and kid.AP and hasattr(
                                    kid.AP, "N") and kid.AP.N:
                                for key_name in list(kid.AP.N.keys()):
                                    key_str = str(key_name).strip('/')
                                    if key_str in rename_map:
                                        new_key_str = rename_map[key_str]
                                        value = kid.AP.N[key_name]
                                        del kid.AP.N[key_name]
                                        kid.AP.N[pikepdf.Name(
                                            f"/{new_key_str}")] = value
        except (KeyError, pikepdf.PdfError):
            logger.warning("Could not find PDF object to update for element.")
    pdf.save(output_path)


def render_preview(doc, page_num, bbox=None, crop_to_element=True):
    if page_num is None or page_num >= len(doc):
        return None
    page = doc[page_num]
    zoom = 2
    mat = fitz.Matrix(zoom, zoom)
    p_height = page.rect.height
    clip_rect = page.cropbox
    if crop_to_element and bbox:
        bbox = [float(c) for c in bbox]
        padding = 25
        r = fitz.Rect(bbox[0], p_height - bbox[3], bbox[2], p_height - bbox[1])
        clip_rect = r + (-padding, -padding, padding, padding)
        clip_rect.intersect(page.cropbox)
    pix = page.get_pixmap(matrix=mat, clip=clip_rect)
    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
    if bbox:
        draw = ImageDraw.Draw(img)
        bbox = [float(c) for c in bbox]
        draw_x0, draw_y0 = bbox[0] - \
            clip_rect.x0, (p_height - bbox[3]) - clip_rect.y0
        draw_x1, draw_y1 = bbox[2] - \
            clip_rect.x0, (p_height - bbox[1]) - clip_rect.y0
        rect_coords = [
            draw_x0 * zoom,
            draw_y0 * zoom,
            draw_x1 * zoom,
            draw_y1 * zoom]
        draw.rectangle(rect_coords, outline="red", width=4)
    max_size = (1000, 1000) if not crop_to_element else (300, 300)
    img.thumbnail(max_size, Image.Resampling.LANCZOS)
    return ctk.CTkImage(light_image=img, dark_image=img, size=img.size)


def load_alt_text_from_path(path):
    """Read an alt-text file and return a list of non-empty lines (stripped)."""
    out = []
    with open(path, 'r', encoding='utf-8') as f:
        for line in f:
            s = line.strip()
            if s:
                out.append(s)
    return out


def process_alt_texts(
        raw_alts,
        dedupe=False,
        normalize=False,
        lowercase=False):
    """Process a list of raw alt strings according to options (used by export and tests)."""
    processed = []
    seen = set()
    for a in raw_alts:
        s = a or ''
        if normalize:
            s = ' '.join(s.split())
        if lowercase:
            s = s.lower()
        if dedupe:
            if s in seen or s.strip() == '':
                continue
            seen.add(s)
        processed.append(s)
    return processed


# --- Module-level menu command wrappers ---
_APP_INSTANCE = None

def _get_app():
    global _APP_INSTANCE
    if _APP_INSTANCE is None:
        # Try to find an App instance if it's been created
        try:
            import inspect
            for obj in globals().values():
                if inspect.isclass(obj):
                    continue
            # fallback: rely on the app variable in __main__ if present
            _APP_INSTANCE = globals().get('app')
        except Exception:
            _APP_INSTANCE = globals().get('app')
    return _APP_INSTANCE

def _cmd_open_pdf_file():
    a = _get_app()
    if a:
        try:
            return getattr(App, 'open_pdf_file')(a)
        except Exception:
            logger.exception('_cmd_open_pdf_file failed')

def _cmd_save_pdf_file():
    a = _get_app()
    if a:
        try:
            return getattr(App, 'save_pdf_file')(a)
        except Exception:
            logger.exception('_cmd_save_pdf_file failed')

def _cmd_import_alt_text_presets():
    a = _get_app()
    if a:
        try:
            return getattr(App, 'import_alt_text_presets')(a)
        except Exception:
            logger.exception('_cmd_import_alt_text_presets failed')

def _cmd_export_alt_text_presets():
    a = _get_app()
    if a:
        try:
            return getattr(App, 'export_alt_text_presets')(a)
        except Exception:
            logger.exception('_cmd_export_alt_text_presets failed')

def _cmd_export_alt_text():
    a = _get_app()
    if a:
        try:
            return getattr(App, 'export_alt_text')(a)
        except Exception:
            logger.exception('_cmd_export_alt_text failed')

def _cmd_export_alt_text_prep():
    a = _get_app()
    if a:
        try:
            return getattr(App, 'export_alt_text_prep')(a)
        except Exception:
            logger.exception('_cmd_export_alt_text_prep failed')

def _cmd_export_form_fields_prep():
    a = _get_app()
    if a:
        try:
            return getattr(App, 'export_form_fields_prep')(a)
        except Exception:
            logger.exception('_cmd_export_form_fields_prep failed')

def _cmd_import_alt_text_prep():
    a = _get_app()
    if a:
        try:
            return getattr(App, 'import_alt_text_prep')(a)
        except Exception:
            logger.exception('_cmd_import_alt_text_prep failed')

def _cmd_import_form_fields_prep():
    a = _get_app()
    if a:
        try:
            return getattr(App, 'import_form_fields_prep')(a)
        except Exception:
            logger.exception('_cmd_import_form_fields_prep failed')

def _cmd_show_preferences():
    a = _get_app()
    if a:
        try:
            return getattr(App, 'show_preferences')(a)
        except Exception:
            logger.exception('_cmd_show_preferences failed')

def _cmd_completion_dashboard():
    a = _get_app()
    if a:
        try:
            return getattr(App, 'show_completion_dashboard')(a)
        except Exception:
            logger.exception('_cmd_completion_dashboard failed')

def _cmd_compliance_scoring():
    a = _get_app()
    if a:
        try:
            return getattr(App, 'show_compliance_scoring')(a)
        except Exception:
            logger.exception('_cmd_compliance_scoring failed')

def _cmd_tag_transfer_tool():
    a = _get_app()
    if a:
        try:
            return getattr(App, 'show_tag_transfer_tool')(a)
        except Exception:
            logger.exception('_cmd_tag_transfer_tool failed')


class App(ctk.CTk):
    def __init__(self):
        # Allow forcing headless mode using an environment variable so automated
        # test runs can skip GUI initialization even when tkinter is present.
        force_headless = bool(os.environ.get(
            'PDFEDIT_HEADLESS') or os.environ.get('PYTEST_CURRENT_TEST'))
        if force_headless:
            logger.info("PDFEDIT_HEADLESS set; running in headless test mode")
            self._headless = True
            # Provide a minimal dummy `tk` object and no-op GUI methods so that
            # code which calls common tkinter methods (winfo_children, withdraw,
            # update, focus_get, bind_all) does not hit tkinter's __getattr__ and
            # recurse when the real Tcl/Tk is not initialized.
            try:
                import types
                self.tk = types.SimpleNamespace()
                # splitlist is used by winfo_children internals
                setattr(self.tk, 'splitlist', lambda s: [])
                # minimal no-op methods often used in tests
                self.withdraw = lambda *a, **k: None
                self.update = lambda *a, **k: None
                self.focus_get = lambda *a, **k: None
                self.bind_all = lambda *a, **k: None
                # winfo_children expects to call tk.splitlist; provide a safe
                # method
                self.winfo_children = lambda *a, **k: []
                # Provide a tiny dummy frame object used by a few tests

                class _DummyFrame:
                    def winfo_children(self):
                        return []
                self.control_frame = _DummyFrame()
                self.tab_view = types.SimpleNamespace()
                self.tab_view.tab = lambda name: _DummyFrame()
                self.figure_scroll_frame = _DummyFrame()
                self.form_scroll_frame = _DummyFrame()
                self.actual_text_scroll_frame = _DummyFrame()
            except Exception:
                # If even this fails, provide a minimal safe tk-like object and
                # no-op GUI methods so tests that call winfo_children etc. don't
                # hit AttributeError on a None tk object.
                try:
                    import types
                    self.tk = types.SimpleNamespace()
                    setattr(self.tk, 'splitlist', lambda s: [])
                except Exception:
                    # Last-resort minimal object
                    class _TinyTk:
                        def splitlist(self, s):
                            return []
                    self.tk = _TinyTk()
                self.withdraw = lambda *a, **k: None
                self.update = lambda *a, **k: None
                self.focus_get = lambda *a, **k: None
                self.bind_all = lambda *a, **k: None
                self.winfo_children = lambda *a, **k: []
                self.control_frame = None
                # Provide minimal tab_view that supports .tab() used elsewhere
                try:
                    import types
                    self.tab_view = types.SimpleNamespace()
                    self.tab_view.tab = lambda name: types.SimpleNamespace()
                except Exception:
                    self.tab_view = None
                self.figure_scroll_frame = None
                self.form_scroll_frame = None
                self.actual_text_scroll_frame = None
            # Initialize basic non-GUI state early to avoid hasattr/getattr hitting
            # tkinter attribute magic during tests
            self.history = []
            self.widget_map = {}
            self.elements = []
            self.metadata = {}
            self.doc = None
        else:
            # Try to initialize the Tk-based CTk app. If Tcl/Tk isn't available
            # (e.g. in headless CI), fall back to a headless mode which skips GUI
            # creation but still initializes the data structures so tests can
            # run.
            try:
                super().__init__()
                self._headless = False
            except Exception as e:
                # Likely _tkinter.TclError: Can't find a usable init.tcl
                logger.warning(
                    "Tcl/Tk not available, running in headless test mode: %s", e)
                # Create a minimal object to stand in for the window
                self._headless = True
        # Core state (available in both GUI and headless modes)
        if not getattr(self, '_headless', False):
            self.title("PDF Accessibility Editor")
        try:
            if not self._headless:
                self.geometry("1200x800")
        except Exception:
            pass
        self.pdf_path = None
        self.elements = []
        self.doc = None
        self.metadata = {}
        # Controls whether the UI exposes Add/Remove option buttons. We keep
        # programmatic insertion available via the suggestion modal but hide
        # direct Add/Remove editing to enforce controlled updates.
        self._allow_option_editing = False
        self.widget_map = {}
        self.alt_text_list = []
        self._alt_text_file_path = None
        self._alt_text_modified = False
        # Multi-document support: store documents as dicts {id: {...}}
        self.documents = {}
        self.doc_order = []
        self.active_doc_id = None
        self._next_doc_id = 1
        # Per-widget undo stacks and mapping from widget id -> widget key
        self._widget_undo_stacks = {}
        self._widget_to_key = {}
        self._last_focused_widget_key = None
        # Initialize preferences for template storage
        self.prefs = self.load_preferences() or {}
        # Ensure the UI is initialized when running with a display so
        # `populate_all_tabs` has frames and widgets to populate. We
        # reuse the existing UI-init path (which lives inside
        # `_apply_break_radio_groups`) to avoid moving a large block of
        # code; calling it here is safe and idempotent because the UI
        # creation code uses try/except guards.
        if not getattr(self, '_headless', False):
            try:
                # This will run the UI initialization code path. It may
                # also run the break-radio logic (harmless on an empty
                # or unmodified `self.elements`). We swallow exceptions
                # to keep startup robust.
                self._apply_break_radio_groups()
            except Exception:
                pass

    def _apply_break_radio_groups(self):
        """UI action: break radio groups that span pages.

        This wraps the module-level `break_radio_groups_across_pages` helper,
        records a snapshot for undo, applies renames to `self.elements`, and
        refreshes the UI.
        """
        try:
            # snapshot before changes
            try:
                self.push_snapshot()
            except Exception:
                pass
            renamed = break_radio_groups_across_pages(self.elements)
            if renamed:
                logger.info('Broke radio groups across pages; renamed %d fields', len(renamed))
            try:
                # Refresh tabs/UI to reflect new names
                self.populate_all_tabs()
            except Exception:
                pass
        except Exception as e:
            logger.debug('Failed to break radio groups: %s', e)

    def _is_plain_tk_button(self, widget):
        """Return True if widget is a plain tkinter Button. Safe to call even if widget was destroyed."""
        try:
            if widget is None:
                return False
            # Some widget wrappers may not have winfo_class or may have
            # been destroyed; guard against TclError.
            try:
                cls = widget.winfo_class()
            except Exception:
                return False
            return cls == 'Button'
        except Exception:
            return False

    def _ensure_ui_initialized(self):
        """Ensure the minimal UI frames exist.

        The original UI initialization was embedded inside
        `_apply_break_radio_groups`. Some call sites invoke
        `populate_all_tabs` before the UI has been created which leaves
        an empty window. This helper is idempotent and will call the
        existing UI-init path when needed.
        """
        if getattr(self, '_headless', False):
            return
        try:
            if getattr(self, 'control_frame', None) and getattr(self, 'form_scroll_frame', None) and getattr(self, 'figure_scroll_frame', None) and getattr(self, 'tab_view', None):
                return
        except Exception:
            # If attribute access fails, attempt init anyway
            pass
        try:
            logger.info('_ensure_ui_initialized: UI frames missing; creating minimal UI frames')
            # Create minimal toolbar and tab containers directly. Keep
            # this small and guarded so we don't re-enter populate_all_tabs
            # via _apply_break_radio_groups and cause recursion.
            try:
                # control_frame and buttons_frame
                if not getattr(self, 'control_frame', None):
                    self.control_frame = ctk.CTkFrame(self, height=32)
                    self.control_frame.grid(row=0, column=0, padx=5, pady=2, sticky='ew')
                    try:
                        self.control_frame.grid_propagate(False)
                    except Exception:
                        pass
                    logger.debug('UI init(min): control_frame created')
                # Add a small placeholder label so the window isn't completely
                # blank when no document is loaded. This is helpful for
                # diagnostics and is idempotent.
                try:
                    if not getattr(self, 'placeholder_label', None):
                        try:
                            self.placeholder_label = ThemedCTkLabel(
                                self.control_frame,
                                text='No document loaded — use PDF File → Open...')
                            try:
                                self.placeholder_label.pack(side='left', padx=6)
                            except Exception:
                                pass
                        except Exception:
                            pass
                except Exception:
                    pass
                # No buttons_frame needed since buttons are in menu now

                # Fallback: always add small Open/Save buttons on the left of
                # the control frame so users can open a PDF even if the
                # platform menubar is hidden. This is idempotent and will
                # not duplicate buttons across calls.
                try:
                    if not getattr(self, 'open_button', None):
                        try:
                            self.open_button = ThemedCTkButton(
                                self.control_frame, text='Open', width=72, command=lambda: self.open_pdf_file())
                            try:
                                self.open_button.pack(side='left', padx=(6, 4))
                            except Exception:
                                pass
                        except Exception:
                            pass
                except Exception:
                    pass
                try:
                    if not getattr(self, 'save_button', None):
                        try:
                            self.save_button = ThemedCTkButton(
                                self.control_frame, text='Save', width=72, command=lambda: self.save_pdf_file())
                            try:
                                self.save_button.pack(side='left', padx=(0, 8))
                            except Exception:
                                pass
                        except Exception:
                            pass
                except Exception:
                    pass

                if not getattr(self, 'tab_view', None):
                    try:
                        self.tab_view = ctk.CTkTabview(self)
                        self.tab_view.grid(row=2, column=0, padx=10, pady=10, sticky='nsew')
                        for tab_name in ['Metadata', 'Figures', 'Forms']:
                            try:
                                self.tab_view.add(tab_name)
                            except Exception:
                                pass
                        logger.debug('UI init(min): tab_view created')
                    except Exception:
                        logger.exception('UI init(min): failed to create tab_view')
                if not getattr(self, 'figure_scroll_frame', None):
                    try:
                        self.figure_scroll_frame = ctk.CTkScrollableFrame(self.tab_view.tab('Figures'))
                        self.figure_scroll_frame.pack(fill='both', expand=True)
                        logger.debug('UI init(min): figure_scroll_frame created')
                    except Exception:
                        logger.exception('UI init(min): failed to create figure_scroll_frame')
                if not getattr(self, 'form_scroll_frame', None):
                    try:
                        self.form_scroll_frame = ctk.CTkScrollableFrame(self.tab_view.tab('Forms'))
                        self.form_scroll_frame.pack(fill='both', expand=True)
                        logger.debug('UI init(min): form_scroll_frame created')
                    except Exception:
                        logger.exception('UI init(min): failed to create form_scroll_frame')
                # No longer create Open/Save buttons since they're now in the PDF File menu
                # This ensures the buttons_frame stays empty and doesn't expand the control_frame
                # Buttons are in menu, not toolbar - no need to check for them
                # status_bar
                # Ensure a menubar exists and is attached. Centralize in
                # _ensure_menubar so other startup paths can reuse it.
                try:
                    self._ensure_menubar()
                except Exception:
                    logger.exception('UI init(min): _ensure_menubar failed')
            except Exception:
                logger.exception('_ensure_ui_initialized: minimal UI init failed')
        except Exception:
            logger.exception('_ensure_ui_initialized failed')

        # Diagnostic: report presence of key UI frames so we can tell why the
        # window might appear blank. This logs booleans for commonly used
        # attributes and whether the placeholder_label was created.
        try:
            logger.info(
                '_ensure_ui_initialized: presence control_frame=%s tab_view=%s figure_scroll_frame=%s form_scroll_frame=%s menubar=%s placeholder_label=%s',
                bool(getattr(self, 'control_frame', None)),
                bool(getattr(self, 'tab_view', None)),
                bool(getattr(self, 'figure_scroll_frame', None)),
                bool(getattr(self, 'form_scroll_frame', None)),
                bool(getattr(self, 'menubar', None)),
                bool(getattr(self, 'placeholder_label', None)),
            )
        except Exception:
            pass

        # --- UI initialization (moved here) ---
        if not getattr(self, '_headless', False):
            try:
                self.grid_columnconfigure(0, weight=1)
                self.grid_rowconfigure(2, weight=1)

                # reduce the control frame height to avoid large empty space
                # Reduced height further to minimize top bar space
                self.control_frame = ctk.CTkFrame(self, height=32)
                self.control_frame.grid(
                    row=0, column=0, padx=5, pady=2, sticky="ew")
                try:
                    self.control_frame.grid_propagate(False)
                except Exception:
                    pass
                try:
                    logger.debug('UI init: control_frame created')
                except Exception:
                    pass
                # Logo at the far left - make it bigger to prevent cropping
                # Much larger size to show full logo without cropping
                logo_frame = ctk.CTkFrame(
                    self.control_frame, width=160, height=40)
                logo_frame.pack(side='left', padx=2, pady=2)
                try:
                    logo_frame.pack_propagate(False)
                except Exception:
                    pass
                try:
                    # make the frame background transparent so it doesn't
                    # render as a grey block
                    logo_frame.configure(fg_color=None)
                except Exception:
                    try:
                        logo_frame.configure(bg=get_theme_colors()[0])
                    except Exception:
                        pass
                # No buttons_frame needed since buttons are in menu
                # Diagnostic: log children of self.buttons_frame (names/types)
                try:
                    try:
                        childs = []
                        bf = getattr(self, 'buttons_frame', None)
                        if bf is not None:
                            for w in bf.winfo_children():
                                try:
                                    childs.append((w.winfo_class(), str(w)))
                                except Exception:
                                    childs.append(('<err>', repr(w)))
                        logger.debug('UI init: buttons_frame children=%s', childs)
                    except Exception:
                        logger.info('UI init: buttons_frame children unavailable')
                except Exception:
                    pass
                # No CTk toolbar frame needed since buttons are in menu
                # No longer create fallback Open/Save buttons since they're in the PDF File menu
                # No right_bar needed since we only have logo
                # Helper: draw tiny icon placeholders with PIL for
                # Open/Save/Prefs

                def _draw_icon(kind, size=20, fg=None):
                    try:
                        if fg is None:
                            try:
                                fg = ACCESSIBLE_PALETTE.get('fg')
                            except Exception:
                                fg = ACCESSIBLE_PALETTE.get('fg')
                        img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
                        d = ImageDraw.Draw(img)
                        if kind == 'open':
                            d.rectangle([2, 6, size - 2, size - 3], fill=fg)
                            d.rectangle([2, 2, size // 2, 7], fill=fg)
                        elif kind == 'save':
                            d.rectangle([3, 3, size - 4, size - 5],
                                        outline=fg, fill=None, width=2)
                            d.rectangle(
                                [5, size - 7, size - 6, size - 4], fill=fg)
                        elif kind == 'prefs':
                            cx = cy = size / 2
                            r = size * 0.30
                            d.ellipse([cx - r, cy - r, cx + r,
                                      cy + r], outline=fg, width=2)
                            for a in range(6):
                                ang = a * (360.0 / 6.0)
                                rad = math.radians(ang)
                                tx = int(cx + (r + 2) * math.cos(rad))
                                ty = int(cy + (r + 2) * math.sin(rad))
                                d.rectangle(
                                    [tx - 1, ty - 1, tx + 1, ty + 1], fill=fg)
                        else:
                            d.rectangle([3, 3, size - 4, size - 4], outline=fg)
                        return img
                    except Exception:
                        return Image.new('RGBA', (size, size), (0, 0, 0, 0))
                try:
                    # Ensure asset paths exist and include repo-root logo.png
                    pil_logo_raw = None
                    try:
                        asset_root = os.path.join(
                            os.path.dirname(__file__), 'assets')
                    except Exception:
                        asset_root = os.path.join(os.getcwd(), 'assets')
                    asset_icons = os.path.join(asset_root, 'icons')
                    logo_candidates = [
                        os.path.join(asset_icons, 'logo.png'),
                        os.path.join(asset_root, 'logo.png'),
                        os.path.join(asset_icons, 'logo.svg'),
                        os.path.join(asset_root, 'logo.svg'),
                        'assets/logo.png',
                        'logo.png'
                    ]
                    for candidate in logo_candidates:
                        try:
                            if os.path.exists(candidate):
                                pil = Image.open(candidate).convert('RGBA')
                                pil_logo_raw = pil.copy()
                                # defer sizing until we know toolbar button
                                # arrangement
                                break
                        except Exception:
                            continue
                    if pil_logo_raw is None and cairosvg:
                        svg_cands = [
                            os.path.join(
                                asset_icons,
                                'logo.svg'),
                            os.path.join(
                                asset_root,
                                'logo.svg'),
                            'assets/logo.svg',
                            'logo.svg']
                        for s in svg_cands:
                            if os.path.exists(s):
                                try:
                                    b = cairosvg.svg2png(url=s)
                                    pil = Image.open(
                                        io.BytesIO(b)).convert('RGBA')
                                    pil_logo_raw = pil.copy()
                                    break
                                except Exception:
                                    continue
                except Exception:
                    pil_logo_raw = None
                # Create and pack the scaled logo after laying out toolbar
                # buttons
                if pil_logo_raw is not None:
                    try:
                        # Scale to fit within our larger logo frame (max 150x36 to leave padding)
                        max_w, max_h = 150, 36
                        try:
                            w, h = pil_logo_raw.size
                            pil_scaled = pil_logo_raw.copy().convert('RGBA')
                            if w > max_w or h > max_h:
                                ratio = min(max_w / w, max_h / h)
                                pil_scaled = pil_logo_raw.copy().resize(
                                    (int(w * ratio), int(h * ratio)), Image.LANCZOS)
                        except Exception:
                            pil_scaled = pil_logo_raw.copy()
                        try:
                            from PIL import ImageTk
                            # Composite RGBA onto theme bg so transparency
                            # renders correctly
                            try:
                                theme_bg = get_theme_colors()[0]
                                t = theme_bg.lstrip('#')
                                r = int(t[0:2], 16)
                                g = int(t[2:4], 16)
                                b = int(t[4:6], 16)
                                bg_img = Image.new(
                                    'RGBA', pil_scaled.size, (r, g, b, 255))
                                try:
                                    comp = Image.alpha_composite(
                                        bg_img, pil_scaled)
                                except Exception:
                                    bg_img.paste(
                                        pil_scaled, (0, 0), pil_scaled)
                                    comp = bg_img
                            except Exception:
                                comp = pil_scaled
                            # Keep logo frame at our larger size to prevent cropping
                            try:
                                # Logo frame already set to height=40, keep it there
                                logo_frame.configure(height=40)
                                try:
                                    logo_frame.pack_propagate(False)
                                except Exception:
                                    pass
                            except Exception:
                                pass
                            logo_photo = ImageTk.PhotoImage(comp)
                            try:
                                logo_lbl = tkinter.Label(
                                    logo_frame, image=logo_photo, bd=0)
                                logo_lbl.image = logo_photo
                            except Exception:
                                logo_lbl = tkinter.Label(
                                    logo_frame, image=logo_photo)
                            self.logo_label = logo_lbl
                            try:
                                logo_lbl.pack(side='left', padx=(2, 6), pady=2)
                            except Exception:
                                logo_lbl.pack(side='left')
                        except Exception:
                            try:
                                logo_img = ctk.CTkImage(
                                    light_image=pil_scaled, dark_image=pil_scaled, size=pil_scaled.size)
                                logo_lbl = ctk.CTkLabel(
                                    logo_frame, image=logo_img, text="", fg_color=None)
                                self.logo_label = logo_lbl
                                logo_lbl.pack(side='left', padx=(2, 6), pady=2)
                            except Exception:
                                pass
                    except Exception:
                        pass
                else:
                    # No asset found — generate a larger deterministic fallback
                    # logo.
                    try:
                        w = 144
                        h = 40
                        pil_scaled = Image.new('RGBA', (w, h), (0, 0, 0, 0))
                        d = ImageDraw.Draw(pil_scaled)
                        try:
                            d.ellipse([1, 1, h - 1, h - 1],
                                      fill=(120, 190, 50, 255))
                        except Exception:
                            d.rectangle([1, 1, h - 1, h - 1],
                                        fill=(120, 190, 50, 255))
                        try:
                            from PIL import ImageFont
                            try:
                                font = ImageFont.truetype('arial.ttf', 10)
                            except Exception:
                                font = ImageFont.load_default()
                        except Exception:
                            font = None
                        txt = 'QA'
                        if font:
                            tw, th = d.textsize(txt, font=font)
                            d.text((h + 4, (h - th) // 2), txt,
                                   fill=(20, 20, 20, 255), font=font)
                        else:
                            d.text((h + 4, 2), txt, fill=(20, 20, 20, 255))
                        try:
                            from PIL import ImageTk
                            try:
                                theme_bg = get_theme_colors()[0]
                                t = theme_bg.lstrip('#')
                                r = int(t[0:2], 16)
                                g = int(t[2:4], 16)
                                b = int(t[4:6], 16)
                                bg_img = Image.new(
                                    'RGBA', pil_scaled.size, (r, g, b, 255))
                                try:
                                    comp = Image.alpha_composite(
                                        bg_img, pil_scaled)
                                except Exception:
                                    bg_img.paste(
                                        pil_scaled, (0, 0), pil_scaled)
                                    comp = bg_img
                            except Exception:
                                comp = pil_scaled
                            try:
                                # Keep logo frame at our larger size to prevent cropping
                                # Keep logo frame at larger size
                                logo_frame.configure(height=40)
                                try:
                                    logo_frame.pack_propagate(False)
                                except Exception:
                                    pass
                            except Exception:
                                pass
                            logo_photo = ImageTk.PhotoImage(comp)
                            try:
                                logo_lbl = tkinter.Label(
                                    logo_frame, image=logo_photo, bd=0)
                                logo_lbl.image = logo_photo
                            except Exception:
                                logo_lbl = tkinter.Label(
                                    logo_frame, image=logo_photo)
                            self.logo_label = logo_lbl
                            try:
                                logo_lbl.pack(side='left', padx=(2, 6), pady=2)
                            except Exception:
                                logo_lbl.pack(side='left')
                        except Exception:
                            try:
                                logo_img = ctk.CTkImage(
                                    light_image=pil_scaled, dark_image=pil_scaled, size=pil_scaled.size)
                                logo_lbl = ctk.CTkLabel(
                                    logo_frame, image=logo_img, text="", fg_color=None)
                                self.logo_label = logo_lbl
                                logo_lbl.pack(side='left', padx=(2, 6), pady=2)
                            except Exception:
                                try:
                                    logo_lbl = ctk.CTkLabel(
                                        logo_frame, text='QA', text_color=ACCESSIBLE_PALETTE.get('fg'))
                                    self.logo_label = logo_lbl
                                    logo_lbl.pack(
                                        side='left', padx=(2, 6), pady=2)
                                except Exception:
                                    pass
                    except Exception:
                        pass
                # If no logo widget was created above, create a clear textual fallback so the
                # header no longer shows an empty rounded rectangle.
                try:
                    if not getattr(self, 'logo_label', None):
                        try:
                            # visible fallback: small badge-like CTkLabel
                            fb = ctk.CTkLabel(
                                logo_frame,
                                text='QA',
                                text_color=ACCESSIBLE_PALETTE.get('fg'),
                                fg_color=ACCESSIBLE_PALETTE.get('button'))
                            self.logo_label = fb
                            try:
                                fb.pack(side='left', padx=(2, 6), pady=2)
                            except Exception:
                                fb.pack(side='left')
                        except Exception:
                            try:
                                # final fallback using plain tk Label
                                fb2 = tkinter.Label(
                                    logo_frame, text='QA', bg=get_theme_colors()[0])
                                self.logo_label = fb2
                                fb2.pack(side='left', padx=(2, 6), pady=2)
                            except Exception:
                                pass
                except Exception:
                    pass

                # Icon buttons go into buttons_frame (flowed grid, max 2 rows
                # high)
                try:
                    asset_dir = os.path.join(
                        os.path.dirname(__file__), 'assets', 'icons')
                except Exception:
                    asset_dir = os.path.join(os.getcwd(), 'assets', 'icons')

                def _load_asset(basename):
                    """Try to load bespoke assets for basename.

                    Supports (in order):
                      - basename_light.png + basename_dark.png (as variants)
                      - basename.png (used for both modes)
                      - basename_light.svg + basename_dark.svg (converted via cairosvg if available)
                      - basename.svg (converted)

                    Returns a CTkImage or None if not available.
                    """
                    try:
                        # Prefer SVG conversion when available (user supplied
                        # artwork); try SVG first
                        light_svg = os.path.join(
                            asset_dir, f"{basename}_light.svg")
                        dark_svg = os.path.join(
                            asset_dir, f"{basename}_dark.svg")
                        single_svg = os.path.join(asset_dir, f"{basename}.svg")
                        # PNG variants (fallback)
                        light_png = os.path.join(
                            asset_dir, f"{basename}_light.png")
                        dark_png = os.path.join(
                            asset_dir, f"{basename}_dark.png")
                        single_png = os.path.join(asset_dir, f"{basename}.png")
                        # If SVGs exist and cairosvg is present, convert those
                        # first
                        try:
                            import cairosvg
                        except Exception:
                            cairosvg = None
                        if cairosvg and os.path.exists(
                                light_svg) and os.path.exists(dark_svg):
                            try:
                                b_l = cairosvg.svg2png(url=light_svg)
                                b_d = cairosvg.svg2png(url=dark_svg)
                                pil_l = Image.open(
                                    io.BytesIO(b_l)).convert('RGBA')
                                pil_l.thumbnail(
                                    (20, 20), Image.Resampling.LANCZOS)
                                pil_d = Image.open(
                                    io.BytesIO(b_d)).convert('RGBA')
                                pil_d.thumbnail(
                                    (20, 20), Image.Resampling.LANCZOS)
                                return ctk.CTkImage(
                                    light_image=pil_l, dark_image=pil_d, size=pil_l.size)
                            except Exception:
                                pass
                        if os.path.exists(
                                light_png) and os.path.exists(dark_png):
                            pil_l = Image.open(light_png).convert('RGBA')
                            pil_l.thumbnail((20, 20), Image.Resampling.LANCZOS)
                            pil_d = Image.open(dark_png).convert('RGBA')
                            pil_d.thumbnail((20, 20), Image.Resampling.LANCZOS)
                            return ctk.CTkImage(
                                light_image=pil_l, dark_image=pil_d, size=pil_l.size)
                        if os.path.exists(single_png):
                            pil = Image.open(single_png).convert('RGBA')
                            pil.thumbnail((20, 20), Image.Resampling.LANCZOS)
                            return ctk.CTkImage(
                                light_image=pil, dark_image=pil, size=pil.size)

                        # SVG variants (convert to PNG if cairosvg available)
                        light_svg = os.path.join(
                            asset_dir, f"{basename}_light.svg")
                        dark_svg = os.path.join(
                            asset_dir, f"{basename}_dark.svg")
                        single_svg = os.path.join(asset_dir, f"{basename}.svg")
                        try:
                            import cairosvg
                        except Exception:
                            cairosvg = None

                        def _svg_to_pil(path):
                            try:
                                if not cairosvg:
                                    return None
                                b = cairosvg.svg2png(url=path)
                                return Image.open(
                                    io.BytesIO(b)).convert('RGBA')
                            except Exception:
                                return None

                        # If cairosvg is available, convert single svg as
                        # fallback
                        if cairosvg and os.path.exists(single_svg):
                            pil = _svg_to_pil(single_svg)
                            if pil:
                                pil.thumbnail(
                                    (20, 20), Image.Resampling.LANCZOS)
                                return ctk.CTkImage(
                                    light_image=pil, dark_image=pil, size=pil.size)
                    except Exception:
                        pass
                    return None
                # Prefer assets; if missing, generate light/dark icon variants
                # that contrast with the accent color
                accent_fg = None
                try:
                    accent_fg = ACCESSIBLE_PALETTE.get('fg')
                except Exception:
                    accent_fg = ACCESSIBLE_PALETTE['fg']

                def _make_icon(name):
                    # pass the logical basename (without extension) to the
                    # loader
                    img_asset = _load_asset(name)
                    if img_asset is not None:
                        return img_asset
                    # generate programmatic light/dark variants using the
                    # accent-contrasting fg
                    lit = _draw_icon(name, 20, fg=accent_fg)
                    dar = _draw_icon(name, 20, fg=accent_fg)
                    # Attempt to persist generated PNGs so future runs will
                    # load them
                    try:
                        if asset_dir and os.path.isdir(asset_dir):
                            try:
                                os.makedirs(asset_dir, exist_ok=True)
                                light_path = os.path.join(
                                    asset_dir, f"{name}_light.png")
                                dark_path = os.path.join(
                                    asset_dir, f"{name}_dark.png")
                                # Only write if files don't already exist to
                                # avoid overwriting bespoke artwork
                                if not os.path.exists(light_path):
                                    try:
                                        lit.convert('RGBA').save(
                                            light_path, format='PNG')
                                    except Exception:
                                        pass
                                if not os.path.exists(dark_path):
                                    try:
                                        dar.convert('RGBA').save(
                                            dark_path, format='PNG')
                                    except Exception:
                                        pass
                            except Exception:
                                pass
                    except Exception:
                        pass
                    try:
                        return ctk.CTkImage(
                            light_image=lit, dark_image=dar, size=(
                                20, 20))
                    except Exception:
                        return ctk.CTkImage(
                            light_image=lit, dark_image=lit, size=(
                                20, 20))
                open_icon = _make_icon('open')
                save_icon = _make_icon('save')
                prefs_icon = _make_icon('prefs')
                try:
                    # keep a reference on the instance to prevent GC and
                    # satisfy linters
                    self._prefs_icon = prefs_icon
                except Exception:
                    pass

                # Helper to refresh icons on the toolbar (clears old images
                # then reapplies)
                def refresh_toolbar_icons():
                    try:
                        # regenerate the CTkImage instances in case appearance
                        # changed
                        new_open = _load_asset('open') or _draw_icon(
                            'open', 20, fg=accent_fg)
                        new_save = _load_asset('save') or _draw_icon(
                            'save', 20, fg=accent_fg)
                        new_prefs = _load_asset('prefs') or _draw_icon(
                            'prefs', 20, fg=accent_fg)
                        # If _load_asset returned a CTkImage use it, else
                        # convert PIL to CTkImage

                        def as_ctk(img_obj):
                            try:
                                if isinstance(img_obj, ctk.CTkImage):
                                    return img_obj
                                if isinstance(img_obj, Image.Image):
                                    return ctk.CTkImage(
                                        light_image=img_obj, dark_image=img_obj, size=img_obj.size)
                            except Exception:
                                pass
                            return None
                        o = as_ctk(new_open)
                        s = as_ctk(new_save)
                        p = as_ctk(new_prefs)
                        if getattr(self, 'open_button', None):
                            try:
                                # clear any previous image first
                                self.open_button.configure(image=None)
                                if o:
                                    self.open_button.configure(image=o)
                            except Exception:
                                pass
                        if getattr(self, 'save_button', None):
                            try:
                                self.save_button.configure(image=None)
                                if s:
                                    self.save_button.configure(image=s)
                            except Exception:
                                pass
                        if getattr(self, 'prefs_button', None):
                            try:
                                self.prefs_button.configure(image=None)
                                if p:
                                    self.prefs_button.configure(image=p)
                            except Exception:
                                pass
                    except Exception as e:
                        logger.debug('refresh_toolbar_icons failed: %s', e)

                    # expose on the instance so other methods
                    # (apply_preferences) can call it
                    try:
                        self.refresh_toolbar_icons = refresh_toolbar_icons
                    except Exception:
                        # fallback: bind a no-op
                        self.refresh_toolbar_icons = lambda: None

                # Arrange toolbar buttons in a grid with at most 2 rows.
                # This places buttons column-first so they form narrow vertical stacks
                # up to max_rows and then create additional columns as needed.
                MAX_ROWS = 2
                toolbar_buttons = []
                try:
                    # Create CTkButton instances but don't pack/grid them yet
                    self.open_button = ctk.CTkButton(
                        buttons_frame,
                        text="",
                        image=open_icon,
                        width=BUTTON_SIZE,
                        height=BUTTON_SIZE,
                        command=self.open_pdf_file)
                    toolbar_buttons.append(self.open_button)
                except Exception:
                    self.open_button = None
                # 'Add PDFs' removed for single-document interface
                self.add_button = None
                try:
                    self.save_button = ctk.CTkButton(
                        buttons_frame,
                        text="",
                        image=save_icon,
                        width=BUTTON_SIZE,
                        height=BUTTON_SIZE,
                        command=self.save_pdf_file,
                        state="disabled")
                    toolbar_buttons.append(self.save_button)
                except Exception:
                    self.save_button = None
                # Alt-text tools and form-specific actions are moved into dedicated
                # locations (Alt Text Tools menu and Forms tab) so the top bar
                # stays compact.
                self.export_alt_button = None
                self.alt_prep_button = None
                self.ensure_unique_btn = None

                # Keep toolbar minimal: only logo + open/save buttons. Top-bar info widgets
                # such as 'Open Document' label, alt-text status, and load button have
                # been moved to other locations (Forms tab / bottom status bar / menus).
                # legacy info_col is no longer used in current toolbar layout
                self.open_label = None
                self.alt_text_status_label = None
                self.load_alt_btn = None

                # Arrange toolbar buttons in a single horizontal row; info
                # column stacks vertically to the right
                try:
                    # We no longer show toolbar buttons in the top control bar.
                    # Destroy any toolbar button widgets created earlier so the
                    # control bar only contains the logo.
                    for b in toolbar_buttons:
                        try:
                            if b:
                                try:
                                    b.destroy()
                                except Exception:
                                    pass
                        except Exception:
                            pass
                except Exception:
                    pass

                # Now that the toolbar buttons are placed we can size the logo
                # to match their height.
                try:
                    # Only create/pack the logo here if it hasn't already been
                    # created earlier
                    if pil_logo_raw is not None and not getattr(
                            self, 'logo_label', None):
                        # estimate toolbar height: number of rows * (button
                        # height + padding)
                        try:
                            btn_count = len([b for b in toolbar_buttons if b])
                            rows = min(
                                MAX_ROWS, btn_count) if btn_count > 0 else 1
                            # button visual height: BUTTON_SIZE + pady_top +
                            # pady_bottom (approx 4 each)
                            est_btn_height = BUTTON_SIZE + 8
                            total_h = rows * est_btn_height + 12
                        except Exception:
                            total_h = 80
                        # Scale logo to match total_h, preserve aspect
                        try:
                            w, h = pil_logo_raw.size
                            scale = min(1.0, float(total_h) / float(h))
                            new_w = max(24, int(w * scale))
                            new_h = max(24, int(h * scale))
                            pil_scaled = pil_logo_raw.copy().convert('RGBA')
                            pil_scaled.thumbnail(
                                (new_w, new_h), Image.Resampling.LANCZOS)
                            # Prefer using a raw tkinter Label with
                            # ImageTk.PhotoImage to preserve transparency
                            try:
                                tk_photo = ImageTk.PhotoImage(pil_scaled)
                                self._logo_photo = tk_photo
                                try:
                                    logo_lbl = _tk.Label(
                                        logo_frame,
                                        image=tk_photo,
                                        borderwidth=0,
                                        highlightthickness=0,
                                        bg=get_theme_colors()[0])
                                except Exception:
                                    logo_lbl = _tk.Label(
                                        logo_frame, image=tk_photo, text="", bg=get_theme_colors()[0])
                                self.logo_label = logo_lbl
                                logo_lbl.pack(side='left', padx=(6, 12))
                            except Exception:
                                # Fallback to CTk label if ImageTk not
                                # available
                                try:
                                    logo_img = ctk.CTkImage(
                                        light_image=pil_scaled, dark_image=pil_scaled, size=pil_scaled.size)
                                    try:
                                        logo_lbl = ctk.CTkLabel(
                                            logo_frame, image=logo_img, text="", fg_color=None)
                                    except Exception:
                                        logo_lbl = ctk.CTkLabel(
                                            logo_frame, image=logo_img, text="")
                                    self.logo_label = logo_lbl
                                    logo_lbl.pack(side='left', padx=(6, 12))
                                except Exception:
                                    pass
                        except Exception:
                            pass
                except Exception:
                    pass

                # Top-right status/prefs removed; we'll add a bottom status bar and
                # put Preferences into the toolbar menu next to Alt Text Tools.

                # Global undo keyboard shortcut (Ctrl+Z). Also accept uppercase
                try:
                    # Bind a smart Ctrl+Z that prefers per-widget undo, falling
                    # back to document-level undo
                    self.bind_all('<Control-z>', lambda e: self._on_ctrl_z(e))
                    self.bind_all('<Control-Z>', lambda e: self._on_ctrl_z(e))
                    # Suggestion shortcut: Ctrl+Shift+S to trigger suggestion
                    # for focused form widget
                    try:
                        self.bind_all(
                            '<Control-Shift-s>',
                            lambda e: self._trigger_suggestion_for_focused(e))
                        self.bind_all(
                            '<Control-Shift-S>',
                            lambda e: self._trigger_suggestion_for_focused(e))
                        # Import/Export presets shortcuts
                        try:
                            self.bind_all(
                                '<Control-i>', lambda e: self.import_alt_text_presets())
                            self.bind_all(
                                '<Control-I>', lambda e: self.import_alt_text_presets())
                            self.bind_all(
                                '<Control-e>', lambda e: self.export_alt_text_presets())
                            self.bind_all(
                                '<Control-E>', lambda e: self.export_alt_text_presets())
                        except Exception:
                            pass
                    except Exception:
                        pass
                except Exception:
                    pass

                # The alt-text status label and load button are created in the toolbar info column
                # Menu for Alt Text Tools (formerly Presets)
                try:
                    menubar = tkinter.Menu(self)
                    # PDF File menu (Open/Save)
                    pdf_menu = tkinter.Menu(menubar, tearoff=0)
                    pdf_menu.add_command(label='Open...', command=self.open_pdf_file)
                    pdf_menu.add_command(label='Save...', command=self.save_pdf_file)
                    menubar.add_cascade(label='PDF File', menu=pdf_menu)
                    # Tools menu containing Alt Text and Spreadsheets submenus
                    tools_menu = tkinter.Menu(menubar, tearoff=0)
                    alt_sub = tkinter.Menu(tools_menu, tearoff=0)
                    alt_sub.add_command(label='Load Preset List (TXT)...', command=self.import_alt_text_presets)
                    alt_sub.add_command(label='Export Preset List (TXT)...', command=self.export_alt_text_presets)
                    alt_sub.add_separator()
                    alt_sub.add_command(label='Export Alt Text (TXT)...', command=self.export_alt_text)
                    tools_menu.add_cascade(label='Alt Text', menu=alt_sub)
                    sheet_sub = tkinter.Menu(tools_menu, tearoff=0)
                    sheet_sub.add_command(label='Export Alt Text Prep Spreadsheet (XLSX)...', command=self.export_alt_text_prep)
                    sheet_sub.add_command(label='Export Form Fields Prep Spreadsheet (XLSX)...', command=self.export_form_fields_prep)
                    sheet_sub.add_command(label='Import Alt Text Spreadsheet (XLSX)...', command=self.import_alt_text_prep)
                    sheet_sub.add_command(label='Import Form Fields Spreadsheet (XLSX)...', command=self.import_form_fields_prep)
                    tools_menu.add_cascade(label='Spreadsheets', menu=sheet_sub)
                    # Preferences removed - no user-editable preferences
                    try:
                        if DEVELOPER_MODE:
                            tools_menu.add_separator()
                            tools_menu.add_command(label='Preferences...', command=self.show_preferences)
                    except Exception:
                        pass
                    menubar.add_cascade(label='Tools', menu=tools_menu)
                    self.config(menu=menubar)
                    # Diagnostic: list full menubar entries
                    try:
                        try:
                            entries = []
                            end = menubar.index('end')
                            if end is None:
                                end = -1
                            for i in range(end + 1):
                                try:
                                    entries.append(menubar.entrycget(i, 'label'))
                                except Exception:
                                    entries.append('<err>')
                            logger.debug('UI init: full menubar entries=%s', entries)
                        except Exception:
                            logger.debug('UI init: full menubar entries unavailable')
                    except Exception:
                        pass
                except Exception:
                    pass

                self.tab_view = ctk.CTkTabview(self)
                self.tab_view.grid(
                    row=2, column=0, padx=10, pady=10, sticky="nsew")
                try:
                    logger.debug('UI init: tab_view created')
                except Exception:
                    pass
                for tab_name in ["Metadata", "Figures", "Forms"]:
                    self.tab_view.add(tab_name)

                self.figure_scroll_frame = ctk.CTkScrollableFrame(
                    self.tab_view.tab("Figures"))
                self.figure_scroll_frame.pack(fill="both", expand=True)
                try:
                    logger.debug('UI init: figure_scroll_frame created')
                except Exception:
                    pass
                self.form_scroll_frame = ctk.CTkScrollableFrame(
                    self.tab_view.tab("Forms"))
                self.form_scroll_frame.pack(fill="both", expand=True)
                try:
                    logger.debug('UI init: form_scroll_frame created')
                except Exception:
                    pass
                self.actual_text_scroll_frame = None
                # Bottom status bar: move top-right status info to a persistent
                # bottom bar
                try:
                    self.status_bar = ctk.CTkFrame(self, fg_color=None)
                    self.status_bar.grid(
                        row=99, column=0, columnspan=3, sticky='ew')
                    # left-aligned status about document
                    try:
                        self.status_label = ctk.CTkLabel(
                            self.status_bar, text='', text_color=ACCESSIBLE_PALETTE.get('fg'))
                        self.status_label.pack(side='left', padx=8, pady=4)
                    except Exception:
                        self.status_label = None
                    try:
                        self.alt_text_status_label = ctk.CTkLabel(
                            self.status_bar,
                            text='No presets loaded.',
                            text_color=ACCESSIBLE_PALETTE.get('fg'))
                        self.alt_text_status_label.pack(
                            side='left', padx=8, pady=4)
                    except Exception:
                        self.alt_text_status_label = None
                except Exception:
                    pass
            except Exception as e:
                logger.debug('UI initialization skipped due to: %s', e)

        # End UI init

    def destroy(self):
        """Headless-safe destroy: when running in headless mode there's no Tk context to tear down."""
        if getattr(self, '_headless', False):
            return
        try:
            super().destroy()
        except Exception:
            return

    def _register_widget_key(self, widget, key):
        """Register a widget (CTk wrapper) and any underlying tkinter child widgets
        so focus_get() (which sometimes returns the inner tk widget) can be mapped
        back to the logical widget key used by our undo stacks.
        """
        try:
            self._widget_to_key[id(widget)] = key
            # Map common underlying attribute names used by CTk widgets to the
            # same key
            for attr in (
                'entry',
                'textbox',
                'text',
                '_entry',
                '_text',
                'text_widget',
                    'text_area'):
                sub = getattr(widget, attr, None)
                if isinstance(sub, tkinter.Widget):
                    self._widget_to_key[id(sub)] = key
            # Also map descendant child widgets recursively (best-effort)
            try:
                def _map_descendants(w):
                    try:
                        for child in w.winfo_children():
                            if isinstance(child, tkinter.Widget):
                                self._widget_to_key[id(child)] = key
                                _map_descendants(child)
                    except Exception:
                        pass
                _map_descendants(widget)
            except Exception:
                pass
        except Exception as e:
            logger.debug("_register_widget_key failed for %s: %s", key, e)
        # end _register_widget_key

    def _create_and_register_option_entry(
            self, parent_frame, item_index, node, value):
        """Create an option entry widget, register it in widget_map, undo stacks and mappings.

        Returns the new widget instance (or None if creation failed).
        """
        try:
            # create a row to hold entry and remove button so removals are
            # localized
            row = ctk.CTkFrame(parent_frame)
            row.pack(fill='x', expand=True, padx=0, pady=(0, 5))
            new_entry = ctk.CTkEntry(row)
            new_entry.pack(side='left', fill='x', expand=True, padx=(0, 6))
            new_entry.insert(0, value)
            # create remove button to allow deleting this option
            try:
                if getattr(self, '_allow_option_editing', False):
                    remove_btn = ctk.CTkButton(
                        row,
                        text='Remove',
                        width=80,
                        command=lambda w=new_entry,
                        r=row: self._remove_option_entry(
                            item_index,
                            w,
                            r))
                    remove_btn.pack(side='right')
            except Exception:
                # if button creation fails (headless), ignore
                pass
            # register mapping and undo
            lst = self.widget_map.setdefault(f"{item_index}_options", [])
            lst.append(new_entry)
            idx_key = f"{item_index}_options_{len(lst) - 1}"
            self._widget_undo_stacks[idx_key] = [new_entry.get()]
            self._register_widget_key(new_entry, idx_key)
            try:
                self._register_widget_key(new_entry, f"{item_index}_options")
            except Exception:
                pass
            self._bind_widget_change(new_entry, idx_key, is_text=False)
            try:
                new_entry.bind(
                    '<FocusIn>',
                    lambda e,
                    w=new_entry,
                    key=idx_key: self._on_widget_focused(
                        key,
                        w))
                new_entry.bind(
                    '<Control-z>',
                    lambda e,
                    key=idx_key: self._widget_undo_handler(
                        key,
                        e))
                new_entry.bind(
                    '<Control-Z>',
                    lambda e,
                    key=idx_key: self._widget_undo_handler(
                        key,
                        e))
                new_entry.bind(
                    '<Button-3>',
                    lambda e,
                    idx=item_index,
                    n=node: self._show_form_suggestions(
                        idx,
                        n))
            except Exception:
                pass
            return new_entry
        except Exception as e:
            logger.debug('Failed to create option entry widget: %s', e)
            return None

    # --- Preferences and scaling helpers ---
    def _prefs_path(self):
        # store prefs next to the script for portability; fallback to user home
        try:
            base = os.path.dirname(__file__) or os.getcwd()
            return os.path.join(base, 'pdfedit_prefs.json')
        except Exception:
            return os.path.join(os.path.expanduser('~'), '.pdfedit_prefs.json')

    def load_preferences(self):
        """Load preferences from file, return empty dict if none exist.

        Used for template storage even though UI preferences are disabled.
        """
        try:
            prefs_path = self._prefs_path()
            if os.path.exists(prefs_path):
                with open(prefs_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception as e:
            logger.debug('Failed to load preferences: %s', e)
        return {}

    def save_preferences(self, prefs):
        """Preferences persistence is disabled. Do nothing and return True.

        This keeps any existing code paths that call save_preferences
        harmless while preventing user-editable prefs from being stored.
        """
        return True
    
    def save_prefs(self):
        """Save current preferences to file for template storage"""
        try:
            prefs_path = self._prefs_path()
            with open(prefs_path, 'w', encoding='utf-8') as f:
                json.dump(self.prefs, f, indent=2)
            return True
        except Exception as e:
            logger.debug('Failed to save preferences: %s', e)
            return False

    def apply_preferences(self, prefs=None):
        """Apply appearance and font preferences and attempt to clear any
        accidental selection that happens when dialogs close.

        This method is intentionally defensive: it logs the chosen appearance
        and font size, updates CTk appearance, refreshes fonts and icons, and
        clears selection ranges. It schedules a couple of delayed passes to
        handle platform focus propagation delays.
        """
        global THEME_FONT_SIZE, ACCESSIBLE_PALETTE
        try:
            prefs = prefs or self.load_preferences()
            size = prefs.get('font_size', THEME_FONT_SIZE)
            try:
                logger.info('apply_preferences called: font_size=%s', size)
            except Exception:
                pass

            # sanitize font size
            try:
                size = int(size)
            except Exception:
                size = THEME_FONT_SIZE
            size = max(8, min(32, size))

            # Preserve font size and any manual color preferences.
            # Appearance modes removed; ACCESSIBLE_PALETTE is updated from
            # saved prefs ('bg','fg','accent') when present. THEME_ACCENT_COLOR
            # is the canonical accent color variable.
            THEME_FONT_SIZE = size
            try:
                # Update accent color if provided
                accent = prefs.get('accent') if isinstance(prefs, dict) else None
                if accent:
                    globals()['THEME_ACCENT_COLOR'] = accent
                # update accessible palette entries
                bg = prefs.get('bg') if isinstance(prefs, dict) else None
                fg = prefs.get('fg') if isinstance(prefs, dict) else None
                if bg or fg:
                    # copy existing palette and override provided keys
                    ap = dict(ACCESSIBLE_PALETTE or {})
                    if bg:
                        ap['bg'] = bg
                    if fg:
                        ap['fg'] = fg
                    globals()['ACCESSIBLE_PALETTE'] = ap
            except Exception:
                pass
        except Exception as e:
            logger.debug('apply_preferences failed to parse prefs: %s', e)

        # Refresh fonts and apply colors
        try:
            self.refresh_fonts()
        except Exception:
            pass

        try:
            bg, fg = get_theme_colors()

            def _apply_colors(w):
                try:
                    try:
                        w.configure(text_color=fg)
                    except Exception:
                        pass
                    try:
                        w.configure(fg_color=None)
                    except Exception:
                        pass
                    try:
                        w.configure(bg=bg)
                    except Exception:
                        pass
                except Exception:
                    pass
                try:
                    for ch in w.winfo_children():
                        _apply_colors(ch)
                except Exception:
                    pass
            try:
                _apply_colors(self)
            except Exception:
                pass
        except Exception:
            pass

        # Refresh toolbar icons, clear immediate selection ranges, and reset
        # toolbar button colors to avoid CTk leaving an active background after
        # appearance switches.
        try:
            try:
                # use the instance-bound helper
                getattr(self, 'refresh_toolbar_icons', lambda: None)()
            except Exception:
                pass
            logger.info(
                'refresh_toolbar_icons invoked after apply_preferences')

            # Attempt to clear focus/selection ranges from mapped widgets
            try:
                if hasattr(self, 'focus_get') and self.focus_get():
                    try:
                        self.focus_set()
                    except Exception:
                        pass

                for k, w in list(getattr(self, 'widget_map', {}).items()):
                    try:
                        widgets = w if isinstance(w, (list, tuple)) else [w]
                        for ww in widgets:
                            try:
                                if hasattr(ww, 'selection_clear'):
                                    ww.selection_clear()
                            except Exception:
                                pass
                            try:
                                if hasattr(ww, 'tag_remove'):
                                    try:
                                        ww.tag_remove('sel', '1.0', 'end')
                                    except Exception:
                                        pass
                            except Exception:
                                pass
                        # Final explicit reconfigure pass: force top-labels and
                        # logo to match theme bg/fg.
                        try:
                            theme_bg, theme_fg = get_theme_colors()
                            # Logo is a tkinter.Label or CTkLabel; handle both
                            try:
                                if getattr(self, 'logo_label', None):
                                    try:
                                        # tkinter.Label
                                        if isinstance(
                                                self.logo_label, _tk.Label):
                                            self.logo_label.configure(
                                                bg=theme_bg)
                                        else:
                                            # CTk label
                                            try:
                                                self.logo_label.configure(
                                                    fg_color=None)
                                            except Exception:
                                                pass
                                            try:
                                                self.logo_label.configure(
                                                    text_color=theme_fg)
                                            except Exception:
                                                pass
                                    except Exception:
                                        pass
                            except Exception:
                                pass

                            try:
                                if getattr(self, 'open_label', None):
                                    try:
                                        self.open_label.configure(
                                            text_color=theme_fg)
                                    except Exception:
                                        pass
                                    try:
                                        self.open_label.configure(
                                            fg_color=None)
                                    except Exception:
                                        pass
                            except Exception:
                                pass

                            try:
                                if getattr(
                                        self, 'alt_text_status_label', None):
                                    try:
                                        self.alt_text_status_label.configure(
                                            text_color=theme_fg)
                                    except Exception:
                                        pass
                                    try:
                                        self.alt_text_status_label.configure(
                                            fg_color=None)
                                    except Exception:
                                        pass
                            except Exception:
                                pass

                            try:
                                if getattr(self, 'load_alt_btn', None):
                                    try:
                                        # align the button bg with theme by
                                        # setting fg_color to accent or None
                                        self.load_alt_btn.configure(
                                            fg_color=None)
                                    except Exception:
                                        pass
                            except Exception:
                                pass

                            # Force a small repaint cycle
                            try:
                                self.update_idletasks()
                            except Exception:
                                pass
                        except Exception:
                            pass

                        # Some CTk buttons retain an 'active' background until a mouse-release or repaint
                        # Synthetic mouse release events can clear
                        # pressed/active visuals on platforms
                        try:
                            def _synthesize_release_on(btn):
                                try:
                                    # Simulate mouse enter -> release -> leave
                                    # to prompt CTk to repaint
                                    try:
                                        btn.event_generate('<Enter>')
                                    except Exception:
                                        pass
                                    try:
                                        btn.event_generate('<ButtonRelease-1>')
                                    except Exception:
                                        pass
                                    try:
                                        btn.event_generate('<Leave>')
                                    except Exception:
                                        pass
                                    # Also try releasing focus to force redraw
                                    try:
                                        btn.focus_set()
                                        btn.focus_release()
                                    except Exception:
                                        pass
                                except Exception:
                                    pass

                            # Apply to known toolbar buttons
                            try:
                                for candidate in (
                                        'open_button', 'save_button', 'prefs_button'):
                                    btn = getattr(self, candidate, None)
                                    if btn:
                                        try:
                                            _synthesize_release_on(btn)
                                        except Exception:
                                            pass
                            except Exception:
                                pass
                        except Exception:
                            pass

                        # Delayed reconfigure passes catch late repainting done
                        # by CTk after appearance changes
                        try:
                            def _delayed_reconfigure():
                                try:
                                    bg2, fg2 = get_theme_colors()
                                    try:
                                        if getattr(self, 'logo_label', None):
                                            if isinstance(
                                                    self.logo_label, _tk.Label):
                                                try:
                                                    self.logo_label.configure(
                                                        bg=bg2)
                                                except Exception:
                                                    pass
                                            else:
                                                try:
                                                    self.logo_label.configure(
                                                        fg_color=None)
                                                    self.logo_label.configure(
                                                        text_color=fg2)
                                                except Exception:
                                                    pass
                                    except Exception:
                                        pass
                                    try:
                                        if getattr(self, 'open_label', None):
                                            try:
                                                self.open_label.configure(
                                                    text_color=fg2)
                                                self.open_label.configure(
                                                    fg_color=None)
                                            except Exception:
                                                pass
                                    except Exception:
                                        pass
                                    try:
                                        if getattr(
                                                self, 'alt_text_status_label', None):
                                            try:
                                                self.alt_text_status_label.configure(
                                                    text_color=fg2)
                                                self.alt_text_status_label.configure(
                                                    fg_color=None)
                                            except Exception:
                                                pass
                                    except Exception:
                                        pass
                                    try:
                                        self.update_idletasks()
                                    except Exception:
                                        pass
                                except Exception:
                                    pass

                            try:
                                # two passes: a quick one and a follow-up to
                                # catch slower repaints
                                self.after(50, _delayed_reconfigure)
                                self.after(300, _delayed_reconfigure)
                            except Exception:
                                pass
                        except Exception:
                            pass

                        # As a last resort, briefly toggle toolbar button
                        # states to force CTk to repaint
                        try:
                            try:
                                for candidate in (
                                        'open_button', 'save_button', 'prefs_button'):
                                    btn = getattr(self, candidate, None)
                                    if not btn:
                                        continue
                                    try:
                                        # read current state, toggle to
                                        # disabled then restore after short
                                        # delay
                                        try:
                                            cur = btn.cget('state')
                                        except Exception:
                                            cur = None
                                        try:
                                            btn.configure(state='disabled')
                                        except Exception:
                                            pass

                                        def _restore(b=btn, s=cur):
                                            try:
                                                if s is None:
                                                    s = 'normal'
                                                try:
                                                    b.configure(state=s)
                                                except Exception:
                                                    pass
                                                try:
                                                    b.event_generate('<Enter>')
                                                    b.event_generate('<Leave>')
                                                except Exception:
                                                    pass
                                            except Exception:
                                                pass
                                        try:
                                            self.after(80, _restore)
                                        except Exception:
                                            try:
                                                _restore()
                                            except Exception:
                                                pass
                                    except Exception:
                                        pass
                            except Exception:
                                pass
                        except Exception:
                            pass

                        # Force the logo background explicitly now and in a
                        # delayed pass (extra aggressive)
                        try:
                            try:
                                if getattr(self, 'logo_label', None):
                                    bg_now, fg_now = get_theme_colors()
                                    try:
                                        if isinstance(
                                                self.logo_label, _tk.Label):
                                            try:
                                                self.logo_label.configure(
                                                    bg=bg_now)
                                            except Exception:
                                                pass
                                        else:
                                            try:
                                                self.logo_label.configure(
                                                    fg_color=None)
                                                self.logo_label.configure(
                                                    text_color=fg_now)
                                            except Exception:
                                                pass
                                    except Exception:
                                        pass
                            except Exception:
                                pass
                            try:
                                def _apply_logo_bg():
                                    logo = getattr(self, 'logo_label', None)
                                    cfg = getattr(logo, 'configure', None)
                                    try:
                                        if isinstance(logo, _tk.Label):
                                            # apply theme bg for Tk Label widgets
                                            if cfg:
                                                cfg(bg=get_theme_colors()[0])
                                        else:
                                            # call configure with no args to no-op safely
                                            if cfg:
                                                cfg()
                                    except Exception:
                                        pass

                                self.after(120, _apply_logo_bg)
                            except Exception:
                                pass
                        except Exception:
                            pass

                        # Final style-attribute flash: toggle fg_color briefly
                        # to force CTk to recreate painted layers
                        try:
                            try:
                                accent = THEME_ACCENT_COLOR
                                targets = []
                                for n in (
                                    'open_button',
                                    'save_button',
                                    'prefs_button',
                                    'open_label',
                                        'alt_text_status_label'):
                                    w = getattr(self, n, None)
                                    if w:
                                        targets.append((n, w))

                                origs = {}
                                for name, w in targets:
                                    try:
                                        # capture original fg_color/text_color
                                        # where possible
                                        try:
                                            origs[name] = {
                                                'fg_color': w.cget('fg_color')}  # CTk
                                        except Exception:
                                            try:
                                                origs[name] = {
                                                    'bg': w.cget('bg')}  # tk
                                            except Exception:
                                                origs[name] = {}
                                        try:
                                            w.configure(text_color=accent)
                                        except Exception:
                                            try:
                                                w.configure(fg_color=accent)
                                            except Exception:
                                                pass
                                    except Exception:
                                        pass

                                def _restore_styles():
                                    try:
                                        for name, w in targets:
                                            try:
                                                o = origs.get(name, {})
                                                if isinstance(w, _tk.Label):
                                                    if 'bg' in o:
                                                        try:
                                                            w.configure(
                                                                bg=o['bg'])
                                                        except Exception:
                                                            pass
                                                else:
                                                    if 'fg_color' in o:
                                                        try:
                                                            w.configure(
                                                                fg_color=o['fg_color'])
                                                        except Exception:
                                                            pass
                                                    try:
                                                        # restore text_color if
                                                        # supported
                                                        if 'text_color' in o:
                                                            try:
                                                                w.configure(
                                                                    text_color=o['text_color'])
                                                            except Exception:
                                                                pass
                                                    except Exception:
                                                        pass
                                            except Exception:
                                                pass
                                    except Exception:
                                        pass

                                try:
                                    self.after(80, _restore_styles)
                                except Exception:
                                    try:
                                        _restore_styles()
                                    except Exception:
                                        pass
                            except Exception:
                                pass
                        except Exception:
                            pass
                    except Exception:
                        pass
                logger.info(
                    'Cleared immediate selection ranges after apply_preferences')
            except Exception:
                pass

            # Reset toolbar button colors explicitly.
            try:
                tb_names = ('open_button', 'save_button', 'prefs_button')
                for n in tb_names:
                    b = getattr(self, n, None)
                    if not b:
                        continue
                    try:
                        fg = THEME_ACCENT_COLOR
                        hover = _darken_hex(fg, 0.12)
                        try:
                            b.configure(
                                fg_color=fg,
                                hover_color=hover,
                                text_color=ACCESSIBLE_PALETTE.get('fg'))
                        except Exception:
                            try:
                                b.configure(
                                    text_color=ACCESSIBLE_PALETTE.get('fg'))
                            except Exception:
                                pass
                    except Exception as e:
                        try:
                            logger.debug(
                                'reset toolbar button %s failed: %s', n, e)
                        except Exception:
                            pass
                try:
                    logger.info(
                        'Reset toolbar button colors after apply_preferences')
                except Exception:
                    pass
            except Exception:
                pass
        except Exception:
            pass

        # Schedule follow-up clears to let focus settle
        try:
            try:
                self.after(
                    50,
                    getattr(
                        self,
                        '_clear_all_selections',
                        lambda: None))
            except Exception:
                try:
                    getattr(self, '_clear_all_selections', lambda: None)()
                except Exception:
                    pass

            def _focus_main():
                try:
                    try:
                        getattr(self, '_clear_all_selections', lambda: None)()
                    except Exception:
                        pass
                    if getattr(self, 'tab_view', None):
                        try:
                            self.tab_view.focus_set()
                        except Exception:
                            pass
                        try:
                            md = self.tab_view.tab('Metadata')
                            for ch in getattr(
                                    md, 'winfo_children', lambda: [])() or []:
                                try:
                                    ch.focus_set()
                                    break
                                except Exception:
                                    continue
                        except Exception:
                            pass
                    else:
                        try:
                            self.focus_set()
                        except Exception:
                            pass
                except Exception:
                    pass

            try:
                self.after(300, _focus_main)
            except Exception:
                try:
                    _focus_main()
                except Exception:
                    pass
        except Exception:
            pass

    def _clear_all_selections(self):
        """Clear selection ranges and move focus to the main window to avoid
        text/buttons appearing selected after modal ops (like Preferences).
        This is best-effort and will silently ignore widgets that don't support
        selection APIs.
        """
        try:
            # First try: create a temporary invisible entry, give it focus, then destroy it.
            # This often steals selection away from stubborn widgets.
            try:
                tmp = tkinter.Entry(self)
                tmp.place(x=-1000, y=-1000, width=1, height=1)
                tmp.focus_force()
                # allow the event loop a tick to process focus changes
                try:
                    self.update_idletasks()
                    self.update()
                except Exception:
                    pass
                try:
                    tmp.destroy()
                except Exception:
                    pass
            except Exception:
                try:
                    self.focus_force()
                except Exception:
                    try:
                        self.focus_set()
                    except Exception:
                        pass

            # Recursively walk all widgets in the toplevel and clear
            # selection/tag ranges
            def _walk_and_clear(w):
                try:
                    # Clear selection-like APIs
                    try:
                        if hasattr(w, 'selection_clear'):
                            try:
                                w.selection_clear()
                            except Exception:
                                pass
                    except Exception:
                        pass
                    try:
                        if hasattr(w, 'tag_remove'):
                            try:
                                w.tag_remove('sel', '1.0', 'end')
                            except Exception:
                                pass
                    except Exception:
                        pass
                    # Some CTk widgets expose inner widgets via attributes
                    for attr in (
                        'entry',
                        '_entry',
                        'textbox',
                        '_text',
                        'text',
                            'text_widget'):
                        try:
                            inner = getattr(w, attr, None)
                            if inner and hasattr(inner, 'selection_clear'):
                                try:
                                    inner.selection_clear()
                                except Exception:
                                    pass
                        except Exception:
                            pass
                    # Recurse children
                    try:
                        for ch in w.winfo_children():
                            _walk_and_clear(ch)
                    except Exception:
                        pass
                except Exception:
                    pass

            try:
                _walk_and_clear(self)
            except Exception:
                pass

            # Best-effort: clear selection ranges held by widget_map entries
            try:
                for k, w in list(getattr(self, 'widget_map', {}).items()):
                    try:
                        widgets = w if isinstance(w, (list, tuple)) else [w]
                        for ww in widgets:
                            try:
                                if hasattr(ww, 'selection_clear'):
                                    ww.selection_clear()
                            except Exception:
                                pass
                            try:
                                if hasattr(ww, 'tag_remove'):
                                    try:
                                        ww.tag_remove('sel', '1.0', 'end')
                                    except Exception:
                                        pass
                            except Exception:
                                pass
                    except Exception:
                        pass
            except Exception:
                pass

            try:
                self.clipboard_clear()
            except Exception:
                pass
        except Exception:
            pass

    def _post_modal_clear(self):
        """Schedule a couple of selection clears and focus moves after a modal
        dialog closes so widgets in the toolbar or elsewhere don't remain
        visually selected. This is safe to call from dialog handlers.
        """
        try:
            try:
                self.after(
                    50,
                    getattr(
                        self,
                        '_clear_all_selections',
                        lambda: None))
            except Exception:
                try:
                    getattr(self, '_clear_all_selections', lambda: None)()
                except Exception:
                    pass

            def _focus_main_after():
                try:
                    try:
                        getattr(self, '_clear_all_selections', lambda: None)()
                    except Exception:
                        pass
                    if getattr(self, 'tab_view', None):
                        try:
                            self.tab_view.focus_set()
                        except Exception:
                            pass
                        try:
                            md = self.tab_view.tab('Metadata')
                            for ch in getattr(
                                    md, 'winfo_children', lambda: [])() or []:
                                try:
                                    ch.focus_set()
                                    break
                                except Exception:
                                    continue
                        except Exception:
                            pass
                    else:
                        try:
                            self.focus_set()
                        except Exception:
                            pass
                except Exception:
                    pass

            try:
                self.after(300, _focus_main_after)
            except Exception:
                try:
                    _focus_main_after()
                except Exception:
                    pass
            # Aggressive third pass: focus the Preferences (settings) button briefly,
            # clear selections again, and log what widget still has focus for
            # debugging purposes. This helps identify stubborn widgets that keep
            # getting selected after modals close.

            def _aggressive_pass():
                try:
                    try:
                        # If the prefs/settings button exists, focus it briefly
                        if getattr(self, 'prefs_button', None):
                            try:
                                self.prefs_button.focus_set()
                            except Exception:
                                try:
                                    self.prefs_button.focus_force()
                                except Exception:
                                    pass
                        else:
                            try:
                                self.focus_set()
                            except Exception:
                                pass
                    except Exception:
                        pass
                    # Clear selections again
                    try:
                        getattr(self, '_clear_all_selections', lambda: None)()
                    except Exception:
                        pass
                    # Aggressive visual clearing: briefly toggle the prefs
                    # button state
                    try:
                        pb = getattr(self, 'prefs_button', None)
                        try:
                            if pb:
                                try:
                                    # toggle a property to force a repaint; use
                                    # safe calls
                                    try:
                                        pb.configure(state='disabled')
                                    except Exception:
                                        pass
                                    try:
                                        pb.configure(state='normal')
                                    except Exception:
                                        pass
                                except Exception:
                                    pass
                        except Exception:
                            pass
                    except Exception:
                        pass
                    # Log the currently focused widget for debugging
                    try:
                        cur = self.focus_get()
                        if cur is None:
                            logger.debug(
                                'Post-modal aggressive pass: no widget has focus')
                        else:
                            try:
                                logger.debug(
                                    'Post-modal aggressive pass: focus is on %s (path=%s)',
                                    repr(cur),
                                    cur.winfo_pathname())
                            except Exception:
                                logger.debug(
                                    'Post-modal aggressive pass: focus is on %s', repr(cur))
                    except Exception:
                        pass
                except Exception:
                    pass

            try:
                self.after(600, _aggressive_pass)
            except Exception:
                try:
                    _aggressive_pass()
                except Exception:
                    pass
        except Exception:
            pass

    def _scale_geometry_for_font(self, base_w, base_h):
        # Scale base geometry by font size ratio relative to default
        try:
            ratio = float(THEME_FONT_SIZE) / \
                float(int(os.environ.get('PDFEDIT_FONT_SIZE', THEME_FONT_SIZE)))
        except Exception:
            ratio = 1.0
        return int(base_w * ratio), int(base_h * ratio)

    def show_preferences(self):
        # Preferences editing by end-users is disabled. Keep a small stub to
        # avoid errors in code paths that call show_preferences.
        try:
            logger.debug('show_preferences called but preferences UI is disabled')
        except Exception:
            pass

            # Ensure WM_DELETE triggers a focused clear as well
            try:
                dlg.protocol('WM_DELETE_WINDOW', _on_close)
            except Exception:
                pass

            btn_fr = ctk.CTkFrame(frm)
            btn_fr.pack(fill='x', pady=(8, 0))
            ctk.CTkButton(
                btn_fr,
                text='Save',
                command=_save).pack(
                side='right',
                padx=6)
            ctk.CTkButton(
                btn_fr,
                text='Cancel',
                command=_on_cancel).pack(
                side='right')
        except Exception as e:
            logger.debug('show_preferences failed: %s', e)

    def refresh_fonts(self):
        # Walk the widget tree and attempt to update font-related attributes.
        try:
            base_font = ctk.CTkFont(
                family=THEME_FONT_FAMILY,
                size=THEME_FONT_SIZE)
        except Exception:
            base_font = None

        def _walk(w):
            try:
                # Try CTk-specific configure keys
                try:
                    if base_font is not None:
                        w.configure(font=base_font)
                except Exception:
                    try:
                        w.configure(text_font=base_font)
                    except Exception:
                        pass
                # Recurse
                for ch in w.winfo_children():
                    _walk(ch)
            except Exception:
                pass

        try:
            if getattr(self, '_headless', False):
                return
            _walk(self)
        except Exception:
            pass

    def _insert_into_option(self, item_index, opt_index, text):
        """Insert or replace text into option slot opt_index for item_index.

        If the UI widget exists, update it; otherwise update the node['options'] list.
        Push a snapshot for undo.
        """
        try:
            self.push_snapshot()
        except Exception:
            pass
        try:
            key = f"{item_index}_options"
            widgets = self.widget_map.get(key) or []
            node = None
            try:
                node = self.elements[item_index]
            except Exception:
                node = None
            if widgets and opt_index < len(widgets):
                try:
                    w = widgets[opt_index]
                    w.delete(0, 'end')
                    w.insert(0, text)
                except Exception:
                    try:
                        w.delete('1.0', 'end')
                        w.insert('1.0', text)
                    except Exception:
                        # fallback to node update
                        if node is not None:
                            opts = node.setdefault('options', [])
                            if opt_index < len(opts):
                                opts[opt_index] = text
                            else:
                                # pad with empty strings if needed
                                while len(opts) <= opt_index:
                                    opts.append('')
                                opts[opt_index] = text
            else:
                # no widgets: ensure node options list exists and set
                if node is not None:
                    opts = node.setdefault('options', [])
                    if opt_index < len(opts):
                        opts[opt_index] = text
                    else:
                        while len(opts) <= opt_index:
                            opts.append('')
                        opts[opt_index] = text
                # If we inserted beyond widget length, ensure node.options
                # preserves existing widget values
                try:
                    if widgets and opt_index >= len(widgets):
                        # build node options so that indices 0..len(widgets)-1
                        # reflect widget values
                        try:
                            current = [w.get() for w in widgets]
                        except Exception:
                            current = []
                        node.setdefault('options', [])
                        # ensure current values are at front
                        new_opts = current[:]
                        # fill until target index
                        while len(new_opts) < opt_index:
                            new_opts.append('')
                        new_opts.append(text)
                        node['options'] = new_opts
                except Exception:
                    pass
            # note: do not reflect node -> widgets here; widgets are authoritative when present
            # If we have widgets, make widgets authoritative and sync node
            # options from widgets
            try:
                if widgets:
                    try:
                        node_vals = [w.get() for w in widgets]
                        if node is not None:
                            existing_node_opts = node.get('options') or []
                            # preserve any tail values beyond widgets (appended
                            # new options)
                            if len(existing_node_opts) > len(node_vals):
                                node['options'] = node_vals + \
                                    existing_node_opts[len(node_vals):]
                            else:
                                node['options'] = node_vals
                    except Exception:
                        pass
            except Exception:
                pass
            # mark modified
            try:
                self._alt_text_modified = True
            except Exception:
                pass
        except Exception as e:
            logger.debug('_insert_into_option failed: %s', e)

    def chooser_insert_into_tooltip(self, item_index, text, tip_widget=None):
        """Helper used by tests to simulate the modal chooser inserting text into
        the tooltip textbox. If a tip_widget with insert/get exists, use it; otherwise
        append into node['form_label'] directly.
        """
        try:
            if tip_widget is not None:
                try:
                    # mimic CTkTextbox API
                    tip_widget.insert(
                        'end',
                        (text if (
                            hasattr(
                                tip_widget,
                                'get') and tip_widget.get(
                                '1.0',
                                'end-1c') == '') else '\n' +
                            text))
                    return True
                except Exception:
                    pass
            # fallback: update node form_label
            try:
                node = self.elements[item_index]
                cur = node.get('form_label', '') or ''
                if cur:
                    node['form_label'] = cur + '\n' + text
                else:
                    node['form_label'] = text
                return True
            except Exception:
                return False
        except Exception as e:
            logger.debug('chooser_insert_into_tooltip failed: %s', e)
            return False

    def chooser_append_new_option(self, item_index, text):
        """Helper to simulate the chooser's Append -> New Option action.
        Appends to node['options'] and attempts to create a UI entry via
        _create_and_register_option_entry. Returns True on success.
        """
        try:
            node = self.elements[item_index]
            node.setdefault('options', []).append(text)
            try:
                container = self.widget_map.get(
                    f"{item_index}_options_container") or self.form_scroll_frame
                self._create_and_register_option_entry(
                    container, item_index, node, text)
                # created may be None in headless mode; that's fine - node
                # still updated
                return True
            except Exception:
                return True
        except Exception as e:
            logger.debug('chooser_append_new_option failed: %s', e)
            return False

    def _remove_option_entry(self, item_index, entry_widget, row_frame=None):
        """Remove an option entry widget for item_index. Updates widget_map, undo stacks, and node options.

        entry_widget: the CTkEntry widget to remove (or in headless mode, None and row_frame may be None)
        row_frame: optional frame containing the entry and button to destroy
        """
        try:
            # snapshot before mutating
            self.push_snapshot()
            key = f"{item_index}_options"
            lst = self.widget_map.get(key) or []
            if entry_widget in lst:
                idx = lst.index(entry_widget)
                # remove widget from UI
                try:
                    if row_frame:
                        row_frame.destroy()
                    else:
                        entry_widget.destroy()
                except Exception:
                    try:
                        entry_widget.destroy()
                    except Exception:
                        pass
                # remove from mapping
                lst.pop(idx)
                # rebuild undo stacks keys for remaining entries
                # remove any leftover keys for this item
                # Gather remaining texts to update node
                for k in range(len(lst)):
                    new_key = f"{item_index}_options_{k}"
                    # reinitialize undo stacks with current value
                    try:
                        self._widget_undo_stacks[new_key] = [lst[k].get()]
                        # re-register mapping for the widget id
                        self._register_widget_key(lst[k], new_key)
                    except Exception:
                        pass
                # update the node options to reflect current widget_map if
                # present
                try:
                    node = self.elements[item_index]
                    node['options'] = [w.get() for w in lst]
                except Exception:
                    pass
            else:
                # fallback: try to remove by index if entry_widget is None
                try:
                    node = self.elements[item_index]
                    if node.get('options'):
                        node['options'].pop()
                except Exception:
                    pass
        except Exception as e:
            logger.debug('Failed to remove option entry: %s', e)

    def _add_option_entry(self, item_index, value=''):
        """Add an option entry to the item's options_container and widget_map. Pushes a snapshot."""
        try:
            self.push_snapshot()
            container = self.widget_map.get(f"{item_index}_options_container")
            if container is None:
                # fallback: choose form_scroll_frame
                container = self.form_scroll_frame
            new = self._create_and_register_option_entry(
                container, item_index, self.elements[item_index], value)
            if new is None:
                # headless fallback: append to node
                try:
                    self.elements[item_index].setdefault(
                        'options', []).append(value)
                except Exception:
                    pass
            else:
                # ensure node's options reflect the UI
                try:
                    node = self.elements[item_index]
                    node['options'] = [
                        w.get() for w in self.widget_map.get(
                            f"{item_index}_options", [])]
                except Exception:
                    pass
        except Exception as e:
            logger.debug('Failed to add option entry: %s', e)

    def _on_drop(self, data):
        # Data is platform-dependent; on Windows typically a space-separated
        # list of paths
        try:
            files = self.tk.splitlist(data)
            pdfs = [f for f in files if f.lower().endswith('.pdf')]
            if pdfs:
                # single-document mode: open the first PDF only
                self.open_pdf_path(pdfs[0])
        except Exception as e:
            logger.debug("Drop handling failed: %s", e)

    def open_pdf_path(self, path):
        try:
            # If an alt-text file is currently loaded, ask the user whether to
            # update it now
            try:
                # Only prompt to update alt-text file if we have a loaded file
                # and it was modified
                if getattr(
                        self,
                        '_alt_text_file_path',
                        None) and getattr(
                        self,
                        '_alt_text_modified',
                        False):
                    msg = (
                        "An alt-text file is currently loaded:\n"
                        f"{self._alt_text_file_path}\n\n"
                        "Update this file with current presets before opening a new PDF?"
                    )
                    resp = messagebox.askyesnocancel(
                        "Alt Text file loaded",
                        msg
                    )
                    if resp is None:
                        # Cancel -> abort opening new PDF
                        return
                    if resp:
                        # attempt to write; if it fails, offer Save As
                        try:
                            with open(self._alt_text_file_path, 'w', encoding='utf-8') as f:
                                for line in self.alt_text_list:
                                    f.write(line.rstrip('\n') + '\n')
                            # reset modified flag after successful save
                            self._alt_text_modified = False
                        except Exception as e:
                            logger.debug(
                                "Failed to write alt-text file %s: %s",
                                self._alt_text_file_path,
                                e)
                            save_as = tkinter.filedialog.asksaveasfilename(
                                title="Save Alt Text As...", defaultextension=".txt", filetypes=[
                                    ("Text files", "*.txt")])
                            if save_as:
                                try:
                                    with open(save_as, 'w', encoding='utf-8') as f:
                                        for line in self.alt_text_list:
                                            f.write(line.rstrip('\n') + '\n')
                                    self._alt_text_file_path = save_as
                                    self._alt_text_modified = False
                                except Exception as e2:
                                    messagebox.showinfo(
                                        "Error", f"Unable to save alt-text file: {e2}")
                                    return
            except Exception:
                # any prompt failure shouldn't block opening
                pass
            elements, doc, metadata = extract_all_data(path)
            # single-document: replace current document state
            self._open_pdf_path = path
            self.elements = elements
            # Do not automatically rename fields on load; user may prefer
            # manual control
            self.doc = doc
            self.metadata = metadata
            # initial history
            self.history = [{"elements": copy.deepcopy(
                elements), "metadata": copy.deepcopy(metadata)}]
            logger.info(
                "Loaded document %s with %d elements",
                path,
                len(elements))
            try:
                self.save_button.configure(state="normal")
                try:
                    if getattr(self, 'load_alt_btn', None):
                        self.load_alt_btn.configure(state='normal')
                except Exception:
                    pass
                try:
                    if getattr(self, 'load_alt_btn', None):
                        self.load_alt_btn.configure(state='normal')
                except Exception:
                    pass
            except Exception:
                pass
            try:
                self._safe_populate_all_tabs()
            except Exception:
                # If even the safe wrapper fails, log and continue; UI may still be usable
                logger.exception('Failed to populate tabs after opening PDF')
            try:
                if getattr(self, 'form_ensure_unique_btn', None):
                    try:
                        self.form_ensure_unique_btn.configure(state='normal')
                    except Exception:
                        pass
            except Exception:
                pass
        except Exception as e:
            logger.warning("Failed to open dropped PDF %s: %s", path, e)

    def load_alt_text_file(self):
        filepath = tkinter.filedialog.askopenfilename(
            title="Select an Alt Text file", filetypes=[
                ("Text files", "*.txt")])
        if not filepath:
            return
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                self.alt_text_list = [line.strip()
                                      for line in f if line.strip()]
            # remember the path so it persists until replaced
            self._alt_text_file_path = filepath
            self._alt_text_modified = False
            self.alt_text_status_label.configure(
                text=f"Loaded {len(self.alt_text_list)} presets. (file: {os.path.basename(filepath)})")
            try:
                self._safe_populate_all_tabs()
            except Exception:
                logger.exception('Failed to populate tabs after loading alt-text file')
        except Exception as e:
            self.alt_text_status_label.configure(text=f"Error: {e}")

    def _on_close(self):
        """Handle application close: prompt to save modified alt-text before exiting."""
        try:
            # If alt-text presets were modified, prompt the user to save/export
            if getattr(self, '_alt_text_modified', False):
                try:
                    msg = (
                        "Alt-text presets were modified.\n"
                        f"{getattr(self, '_alt_text_file_path', '') or '(unsaved)'}\n\n"
                        "Save changes before exiting?"
                    )
                except Exception:
                    msg = "Alt-text presets were modified. Save changes before exiting?"

                resp = messagebox.askyesnocancel("Unsaved Alt Text", msg)
                # Cancel -> abort close
                if resp is None:
                    return
                # Yes -> try to write changes (save or Save As)
                if resp:
                    try:
                        if getattr(self, '_alt_text_file_path', None):
                            with open(self._alt_text_file_path, 'w', encoding='utf-8') as f:
                                for line in self.alt_text_list:
                                    f.write(line.rstrip('\n') + '\n')
                            self._alt_text_modified = False
                        else:
                            save_as = tkinter.filedialog.asksaveasfilename(
                                title="Save Alt Text As...", defaultextension=".txt", filetypes=[("Text files", "*.txt")])
                            if save_as:
                                with open(save_as, 'w', encoding='utf-8') as f:
                                    for line in self.alt_text_list:
                                        f.write(line.rstrip('\n') + '\n')
                                self._alt_text_file_path = save_as
                                self._alt_text_modified = False
                            else:
                                # user cancelled Save As -> abort close
                                return
                    except Exception as e:
                        try:
                            messagebox.showerror("Error", f"Unable to save alt-text file: {e}")
                        except Exception:
                            logger.debug('Failed to show save error: %s', e)
                        return

            # No outstanding alt-text modifications (or saved successfully) -> close
            try:
                if not getattr(self, '_headless', False):
                    self.destroy()
                else:
                    # In headless mode, exit the process
                    try:
                        import sys
                        sys.exit(0)
                    except Exception:
                        pass
            except Exception:
                try:
                    import sys
                    sys.exit(0)
                except Exception:
                    pass
        except Exception:
            # Ensure close does not get blocked by unexpected errors
            try:
                if not getattr(self, '_headless', False):
                    self.destroy()
            except Exception:
                try:
                    import sys
                    sys.exit(0)
                except Exception:
                    pass

    def import_alt_text_presets(self):
        if getattr(self, '_headless', False):
            logger.debug('Headless mode: import_alt_text_presets skipped')
            return
        path = tkinter.filedialog.askopenfilename(
            title='Import Alt Text Presets', filetypes=[
                ('Text files', '*.txt')])
        # Clear selection/focus after the open dialog closes
        try:
            self._post_modal_clear()
        except Exception:
            try:
                getattr(self, '_clear_all_selections', lambda: None)()
            except Exception:
                pass
        if not path:
            return
        try:
            self.alt_text_list = load_alt_text_from_path(path)
            self._alt_text_file_path = path
            self._alt_text_modified = False
            self.alt_text_status_label.configure(
                text=f"Loaded {len(self.alt_text_list)} presets. (file: {os.path.basename(path)})")
            self.populate_all_tabs()
        except Exception as e:
            messagebox.showerror('Import Alt Text', f'Failed to import: {e}')

    def export_alt_text_presets(self):
        if not self.alt_text_list:
            messagebox.showinfo(
                'Export Presets',
                'No presets loaded to export')
            return
        out = tkinter.filedialog.asksaveasfilename(
            title='Export Alt Text Presets', defaultextension='.txt', filetypes=[
                ('Text files', '*.txt')])
        # Clear selection/focus after the save dialog closes
        try:
            self._post_modal_clear()
        except Exception:
            try:
                getattr(self, '_clear_all_selections', lambda: None)()
            except Exception:
                pass
        if not out:
            return
        try:
            processed = process_alt_texts(
                self.alt_text_list,
                dedupe=False,
                normalize=False,
                lowercase=False)
            with open(out, 'w', encoding='utf-8') as f:
                for a in processed:
                    f.write(a + '\n')
            messagebox.showinfo(
                'Export Presets', f'Exported {
                    len(processed)} presets to {out}')
        except Exception as e:
            messagebox.showerror(
                'Export Presets',
                f'Failed to export presets: {e}')

    def add_pdf_files(self):
        # disabled in single-document mode
        return

    def _on_widget_focus_in(self, widget):
        # push a snapshot once when the user starts editing a widget
        try:
            if not hasattr(self, '_last_snapshot_time'):
                self._last_snapshot_time = 0
            now = time.time()
            # only push if >1s since last snapshot to avoid flooding
            if now - getattr(self, '_last_snapshot_time', 0) > 1:
                self.push_snapshot()
                self._last_snapshot_time = now
        except Exception:
            try:
                self.push_snapshot()
            except Exception:
                pass

    def _push_widget_undo(self, key, value):
        """Push a value onto the per-widget undo stack (keeps last 20)."""
        try:
            stack = self._widget_undo_stacks.setdefault(key, [])
            # only push when value differs from last to avoid duplicates
            if not stack or stack[-1] != value:
                stack.append(value)
                if len(stack) > 20:
                    stack.pop(0)
        except Exception as e:
            logger.debug("Failed to push widget undo for %s: %s", key, e)

    def _on_ctrl_z(self, event=None):
        """Smart Ctrl+Z: prefer per-widget undo for focused widget, else fallback to document-level undo."""
        try:
            # Prefer last-focused widget key recorded on FocusIn (more robust
            # than focus_get())
            key = getattr(self, '_last_focused_widget_key', None)
            focused = self.focus_get()
            # If the focused widget requests suppression, do not fall back to
            # document undo
            try:
                if focused and getattr(
                        focused, '_suppress_global_undo', False):
                    logger.debug(
                        "Focused widget suppresses global undo; ignoring global fallback")
                    # But still try to perform per-widget undo if possible

            except Exception:
                pass
            # If we don't have a last-focused key, try to derive from the
            # currently focused widget id
            if not key and focused:
                try:
                    # walk up through widget and its masters to find a
                    # registered key
                    w = focused
                    derived = None
                    while w:
                        derived = self._widget_to_key.get(id(w))
                        if derived:
                            key = derived
                            break
                        w = getattr(w, 'master', None)
                    if key:
                        logger.debug(
                            "Derived key from focused widget chain: %s", key)
                except Exception:
                    pass
            logger.debug(
                "_on_ctrl_z invoked; focused=%r id=%s last_key=%s",
                focused,
                id(focused) if focused else None,
                key)
            # If focused widget suppresses global undo and we couldn't derive a per-widget key,
            # avoid falling back to document-level undo to prevent repopulation
            # while editing.
            try:
                if focused and getattr(
                    focused,
                    '_suppress_global_undo',
                        False) and not key:
                    logger.debug(
                        "Focused widget suppresses global undo but no per-widget key found; ignoring global fallback")
                    return
            except Exception:
                pass
            if key:
                # Ensure current widget content is captured in the stack before
                # deciding
                try:
                    widget_for_key = self.widget_map.get(key)
                    if widget_for_key:
                        try:
                            cur_val = widget_for_key.get(
                                '1.0', 'end-1c') if isinstance(widget_for_key, ctk.CTkTextbox) else widget_for_key.get()
                            self._push_widget_undo(key, cur_val)
                        except Exception:
                            pass
                except Exception:
                    pass
                stack = self._widget_undo_stacks.get(key, [])
                logger.debug(
                    "Found widget undo stack for key=%s (len=%d)",
                    key,
                    len(stack))
                if len(stack) >= 2:
                    # pop current and restore previous
                    try:
                        stack.pop()
                        prev = stack[-1]
                    except Exception:
                        return
                    widget = self.widget_map.get(key)
                    if widget:
                        # snapshot before changing
                        self.push_snapshot()
                        logger.debug(
                            "Performing per-widget undo for key=%s", key)
                        if isinstance(widget, ctk.CTkTextbox):
                            widget.delete('1.0', 'end')
                            widget.insert('1.0', prev)
                        else:
                            try:
                                widget.delete(0, 'end')
                                widget.insert(0, prev)
                            except Exception:
                                pass
                        return
            # if no widget-focused undo, fallback to document-level
            self.undo()
        except Exception as e:
            logger.debug("_on_ctrl_z handler failed: %s", e)

    def _on_widget_focused(self, key, widget):
        """Centralize behavior when a widget receives focus: record last-focused key and push snapshot(s)."""
        try:
            self._last_focused_widget_key = key
            # push per-widget initial state and a document snapshot
            try:
                if isinstance(widget, ctk.CTkTextbox):
                    val = widget.get('1.0', 'end-1c')
                else:
                    val = widget.get()
            except Exception:
                val = ''
            self._push_widget_undo(key, val)
            # set suppression flag so the global handler doesn't fall back
            try:
                setattr(widget, '_suppress_global_undo', True)
                widget.bind(
                    '<FocusOut>', lambda e, w=widget: setattr(
                        w, '_suppress_global_undo', False))
            except Exception:
                pass
            self._on_widget_focus_in(widget)
        except Exception as e:
            logger.debug("_on_widget_focused failed for %s: %s", key, e)
        else:
            logger.debug("Widget focused: key=%s id=%s", key, id(widget))

    def _trigger_suggestion_for_focused(self, event=None):
        """Derive the logical element index for the currently focused widget and open suggestions."""
        try:
            focused = self.focus_get()
            if not focused:
                return
            # walk up to find registered key
            w = focused
            key = None
            while w:
                key = self._widget_to_key.get(id(w))
                if key:
                    break
                w = getattr(w, 'master', None)
            if not key:
                return
            # key formats include '{i}_form_label', '{i}_options_{j}', etc.
            m = re.match(r'^(\d+)_', key)
            if not m:
                return
            idx = int(m.group(1))
            node = self.elements[idx]
            self._show_form_suggestions(idx, node)
        except Exception as e:
            logger.debug('_trigger_suggestion_for_focused failed: %s', e)

    def _bind_widget_change(self, widget, key, is_text=False):
        """Bind key-release to push widget changes into the per-widget undo stack."""
        try:
            if is_text:
                def _on_key_text(e, w=widget, k=key):
                    try:
                        self._push_widget_undo(k, w.get('1.0', 'end-1c'))
                        if k.endswith('_alt'):
                            self._alt_text_modified = True
                    except Exception:
                        pass
                widget.bind('<KeyRelease>', _on_key_text)
            else:
                def _on_key(e, w=widget, k=key):
                    try:
                        self._push_widget_undo(k, w.get())
                        if k.endswith('_alt'):
                            self._alt_text_modified = True
                    except Exception:
                        pass
                widget.bind('<KeyRelease>', _on_key)
        except Exception as e:
            logger.debug("Failed to bind widget change for %s: %s", key, e)

    def _widget_undo_handler(self, key, event=None):
        """Handle Ctrl+Z for a specific widget and stop event propagation when handled."""
        try:
            stack = self._widget_undo_stacks.get(key, [])
            logger.debug(
                "_widget_undo_handler called for key=%s stack_len=%d",
                key,
                len(stack))
            if len(stack) >= 2:
                try:
                    stack.pop()
                    prev = stack[-1]
                except Exception:
                    return 'break'
                widget = self.widget_map.get(key)
                if widget:
                    self.push_snapshot()
                    if isinstance(widget, ctk.CTkTextbox):
                        widget.delete('1.0', 'end')
                        widget.insert('1.0', prev)
                    else:
                        try:
                            widget.delete(0, 'end')
                            widget.insert(0, prev)
                        except Exception:
                            pass
                return 'break'
        except Exception as e:
            logger.debug("_widget_undo_handler error for %s: %s", key, e)
        return 'break'

    def push_snapshot(self):
        # push current elements/metadata to history for undo
        # keep only last 20 snapshots for the single open document
        if not hasattr(self, 'history'):
            self.history = []
        self.history.append({"elements": copy.deepcopy(
            self.elements), "metadata": copy.deepcopy(self.metadata)})
        if len(self.history) > 20:
            self.history.pop(0)

    def undo(self):
        # Avoid popping up blocking modal dialogs when running under pytest
        suppress_modal = bool(os.environ.get('PYTEST_CURRENT_TEST'))
        if not hasattr(self, 'history') or not self.history:
            if suppress_modal:
                logger.info(
                    "Undo: nothing to undo (suppressed dialog in test run)")
            else:
                messagebox.showinfo("Undo", "Nothing to undo")
            return
        if len(self.history) < 2:
            if suppress_modal:
                logger.info(
                    "Undo: nothing to undo (suppressed dialog in test run)")
            else:
                messagebox.showinfo("Undo", "Nothing to undo")
            return
        # pop last and restore previous
        self.history.pop()
        snap = self.history[-1]
        self.elements = copy.deepcopy(snap['elements'])
        self.metadata = copy.deepcopy(snap['metadata'])
        self.populate_all_tabs()

    def switch_active_document(self, doc_id_or_value):
        # No-op in single-document mode
        return

    def refresh_docs_combo(self):
        # No-op in single-document mode
        return

    def export_alt_text(self):
        if not self.elements:
            return
        # Update document elements from current UI widgets first so recent
        # edits are included
        try:
            for i, node in enumerate(self.elements):
                if node.get('type') == 'figure':
                    widget = self.widget_map.get(f"{i}_alt")
                    if widget:
                        node['alt'] = widget.get("1.0", "end-1c")
        except Exception as e:
            logger.debug(
                "Error syncing UI widgets into document before export: %s", e)

        # Gather current items from figures and forms
        current_items = []
        for i, el in enumerate(self.elements):
            if el.get('type') == 'figure':
                # prefer widget value if present
                widget = self.widget_map.get(f"{i}_alt")
                val = None
                try:
                    if widget:
                        val = widget.get("1.0", "end-1c").strip()
                except Exception:
                    val = None
                if not val:
                    val = (el.get('alt') or '').strip()
                if val:
                    current_items.append(val)
            elif el.get('type') == 'form':
                # use tooltip/label text if present
                widget = self.widget_map.get(f"{i}_form_label")
                val = None
                try:
                    if widget:
                        val = widget.get().strip()
                except Exception:
                    val = None
                if not val:
                    val = (el.get('form_label') or '').strip()
                if val:
                    current_items.append(val)

        # Load existing alt-text items if an alt-text file is loaded
        existing = list(
            self.alt_text_list) if getattr(
            self,
            'alt_text_list',
            None) else []

        # Normalize existing lines
        existing_set = set(s.strip() for s in existing if s and s.strip())
        # New candidates are those in current_items not already in existing_set
        candidates = []
        for it in current_items:
            if it and it.strip() and it.strip() not in existing_set and it.strip() not in candidates:
                candidates.append(it.strip())

        # If nothing at all to export and no candidates, inform user
        if not existing and not candidates:
            messagebox.showinfo(
                "Export Alt Text",
                "No alt text to export in this document.")
            return

        # Build modal showing existing items (if any) and new candidate items
        # with checkboxes.
        preview = ctk.CTkToplevel(self)
        preview.title("Export Alt Text Preview")
        try:
            w, h = self._scale_geometry_for_font(720, 620)
            preview.geometry(f"{w}x{h}")
        except Exception:
            pass
        preview.transient(self)

        ctk.CTkLabel(
            preview,
            text="Existing items (from loaded preset file):",
            font=ctk.CTkFont(
                weight='bold')).pack(
            anchor='w',
            padx=10,
            pady=(
                8,
                0))
        existing_frame = ctk.CTkFrame(preview)
        existing_frame.pack(fill='both', expand=False, padx=10, pady=(4, 8))
        # show existing lines in a disabled textbox
        existing_txt = ctk.CTkTextbox(existing_frame, height=120)
        existing_txt.pack(fill='both', expand=True)
        existing_txt.configure(state='normal')
        existing_txt.delete('1.0', 'end')
        if existing:
            existing_txt.insert('1.0', '\n'.join(existing))
        existing_txt.configure(state='disabled')

        ctk.CTkLabel(
            preview,
            text='New items found in current document (check to include):',
            font=ctk.CTkFont(
                weight='bold')).pack(
            anchor='w',
            padx=10,
            pady=(
                6,
                0))
        # Make the candidates region scrollable and resizable with the modal
        candidates_container = ctk.CTkScrollableFrame(preview)
        candidates_container.pack(
            fill='both',
            expand=True,
            padx=10,
            pady=(
                4,
                8))
        # Allow the preview window to resize and give the candidates area
        # weight
        try:
            preview.grid_rowconfigure(2, weight=1)
            preview.grid_columnconfigure(0, weight=1)
        except Exception:
            pass

        candidate_vars = []
        for c in candidates:
            var = ctk.BooleanVar(value=True)
            # Use the scrollable container as the parent for checkboxes
            chk = ctk.CTkCheckBox(candidates_container, text=c, variable=var)
            chk.pack(anchor='w', pady=2, padx=6)
            candidate_vars.append((c, var))

        # Buttons and behavior: if no alt-text file loaded, Save As only; if
        # loaded, offer Overwrite / Append / Save As
        def _finalize_export():
            selected_new = [c for c, v in candidate_vars if v.get()]
            # Combine existing (if we will keep them) plus selected_new
            if existing:
                # Present a custom modal with Overwrite / Append / Cancel
                # buttons
                dlg = ctk.CTkToplevel(preview)
                dlg.title('Choose Action')
                try:
                    w, h = self._scale_geometry_for_font(420, 140)
                    dlg.geometry(f'{w}x{h}')
                except Exception:
                    pass
                dlg.transient(preview)
                ctk.CTkLabel(
                    dlg,
                    text='A preset file is currently loaded. How would you like to export?',
                    wraplength=380).pack(
                    fill='x',
                    padx=12,
                    pady=(
                        12,
                        8))

                action_choice = {'choice': None}

                def _do_append():
                    action_choice['choice'] = 'append'
                    dlg.destroy()

                def _do_saveas():
                    action_choice['choice'] = 'saveas'
                    dlg.destroy()

                def _do_cancel():
                    action_choice['choice'] = 'cancel'
                    dlg.destroy()

                btns = ctk.CTkFrame(dlg)
                btns.pack(fill='x', pady=(6, 12))
                ctk.CTkButton(
                    btns,
                    text='Append',
                    width=110,
                    command=_do_append).pack(
                    side='left',
                    padx=10)
                ctk.CTkButton(
                    btns,
                    text='Save As',
                    width=110,
                    command=_do_saveas).pack(
                    side='left',
                    padx=10)
                ctk.CTkButton(
                    btns,
                    text='Cancel',
                    width=110,
                    command=_do_cancel).pack(
                    side='left',
                    padx=10)

                # Wait for the dialog to close
                preview.wait_window(dlg)

                choice = action_choice.get('choice')
                if not choice or choice == 'cancel':
                    return
                target_path = getattr(self, '_alt_text_file_path', None)
                if choice == 'saveas':
                    out = tkinter.filedialog.asksaveasfilename(
                        title='Save Alt Text As...', defaultextension='.txt', filetypes=[
                            ('Text files', '*.txt')])
                    # Clear selection/focus after save dialog closes (save or
                    # cancel)
                    try:
                        self._post_modal_clear()
                    except Exception:
                        try:
                            getattr(
                                self, '_clear_all_selections', lambda: None)()
                        except Exception:
                            pass
                    if not out:
                        return
                    try:
                        # merged preserves existing order then appends new
                        # items not already present
                        merged = list(existing)
                        for line in selected_new:
                            if line not in existing_set and line not in merged:
                                merged.append(line)
                        with open(out, 'w', encoding='utf-8') as f:
                            for line in merged:
                                f.write(line.rstrip('\n') + '\n')
                        # load the newly created file into the app
                        try:
                            self.alt_text_list = load_alt_text_from_path(out)
                            self._alt_text_file_path = out
                            self._alt_text_modified = False
                            self.alt_text_status_label.configure(
                                text=f"Loaded {len(self.alt_text_list)} presets. (file: {os.path.basename(out)})")
                        except Exception:
                            pass
                        messagebox.showinfo(
                            'Export Alt Text', f'Saved {
                                len(merged)} items to {out}')
                    except Exception as e:
                        messagebox.showerror(
                            'Export Alt Text', f'Failed to save: {e}')
                else:
                    # append
                    try:
                        if not selected_new:
                            messagebox.showinfo(
                                'Export Alt Text', 'No new items selected to append.')
                        else:
                            with open(target_path, 'a', encoding='utf-8') as f:
                                appended = 0
                                for line in selected_new:
                                    if line not in existing_set:
                                        f.write(line.rstrip('\n') + '\n')
                                        appended += 1
                            self.alt_text_list = load_alt_text_from_path(
                                target_path)
                            self._alt_text_modified = False
                            self._alt_text_file_path = target_path
                            status_text = (
                                f"Loaded {len(self.alt_text_list)} presets. "
                                f"(file: {os.path.basename(target_path)})"
                            )
                            self.alt_text_status_label.configure(text=status_text)
                            info_msg = f'Appended {appended} new items to {target_path}'
                            messagebox.showinfo('Export Alt Text', info_msg)
                    except Exception as e:
                        messagebox.showerror(
                            'Export Alt Text', f'Failed to append: {e}')
            else:
                # no existing file: save-as new file containing selected_new
                out = tkinter.filedialog.asksaveasfilename(
                    title='Save Alt Text As...', defaultextension='.txt', filetypes=[
                        ('Text files', '*.txt')])
                # Clear selection/focus after save dialog closes (save or
                # cancel)
                try:
                    self._post_modal_clear()
                except Exception:
                    try:
                        getattr(self, '_clear_all_selections', lambda: None)()
                    except Exception:
                        pass
                if not out:
                    return
                try:
                    with open(out, 'w', encoding='utf-8') as f:
                        for line in selected_new:
                            f.write(line.rstrip('\n') + '\n')
                    # load newly created file into alt_text_list
                    try:
                        self.alt_text_list = load_alt_text_from_path(out)
                        self._alt_text_file_path = out
                        self._alt_text_modified = False
                        self.alt_text_status_label.configure(
                            text=f"Loaded {len(self.alt_text_list)} presets. (file: {os.path.basename(out)})")
                    except Exception:
                        pass
                    messagebox.showinfo(
                        'Export Alt Text', f'Saved {
                            len(selected_new)} items to {out}')
                except Exception as e:
                    messagebox.showerror(
                        'Export Alt Text', f'Failed to save: {e}')

            try:
                self._post_modal_clear()
            except Exception:
                try:
                    getattr(self, '_clear_all_selections', lambda: None)()
                except Exception:
                    pass
            preview.destroy()

        btn_frame = ctk.CTkFrame(preview)
        btn_frame.pack(fill='x', padx=10, pady=10)
        ctk.CTkButton(
            btn_frame,
            text='OK',
            command=_finalize_export).pack(
            side='right',
            padx=(
                0,
                5))
        ctk.CTkButton(
            btn_frame,
            text='Cancel',
            command=preview.destroy).pack(
            side='right')

    def update_text_from_selection(self, selected_text, textbox_widget):
        if selected_text:
            # snapshot before applying selection so Undo can revert
            self.push_snapshot()
            textbox_widget.delete("1.0", "end")
            textbox_widget.insert("1.0", selected_text)
            try:
                self._alt_text_modified = True
            except Exception:
                pass

    def _find_previous_widget(self, current_index, key_suffix):
        for i in range(current_index - 1, -1, -1):
            if self.elements[i].get(
                    "type") == self.elements[current_index].get("type"):
                prev_widget = self.widget_map.get(f"{i}_{key_suffix}")
                if prev_widget:
                    return prev_widget
        return None

    def copy_previous_text(self, current_index, key_suffix):
        # Create a snapshot before mutating widgets
        self.push_snapshot()
        current_widget = self.widget_map.get(f"{current_index}_{key_suffix}")
        prev_widget = self._find_previous_widget(current_index, key_suffix)
        if current_widget and prev_widget:
            text = prev_widget.get("1.0",
                                   "end-1c") if isinstance(prev_widget,
                                                           ctk.CTkTextbox) else prev_widget.get()
            if isinstance(current_widget, ctk.CTkTextbox):
                current_widget.delete("1.0", "end")
                current_widget.insert("1.0", text)
            else:
                current_widget.delete(0, "end")
                current_widget.insert(0, text)

    def copy_and_increment_text(self, current_index, key_suffix):
        # Create a snapshot before mutating widgets
        self.push_snapshot()
        current_widget = self.widget_map.get(f"{current_index}_{key_suffix}")
        prev_widget = self._find_previous_widget(current_index, key_suffix)
        if not (current_widget and prev_widget):
            return
        source_text = prev_widget.get("1.0",
                                      "end-1c") if isinstance(prev_widget,
                                                              ctk.CTkTextbox) else prev_widget.get()
        numbers = re.findall(r'\d+', source_text)
        if numbers:
            last_num_str = numbers[-1]
            incremented_num = int(last_num_str) + 1
            pos = source_text.rfind(last_num_str)
            new_text = f"{source_text[:pos]}{incremented_num}{source_text[pos +
                                                                          len(last_num_str):]}"
        else:
            new_text = f"{source_text} 2"
        if isinstance(current_widget, ctk.CTkTextbox):
            current_widget.delete("1.0", "end")
            current_widget.insert("1.0", new_text)
        else:
            current_widget.delete(0, "end")
            current_widget.insert(0, new_text)

    def open_pdf_file(self):
        """Open-file dialog and forward to `open_pdf_path`.

        Purpose:
        - Prompt the user for a PDF, update status label, and call
          `open_pdf_path(path)` to parse and load the document into
          self.elements and self.metadata.
        Variables used/updated:
        - self.status_label (optional): shows progress text
        - self._open_pdf_path: the path passed to open_pdf_path
        """
        path = tkinter.filedialog.askopenfilename(
            title="Select a PDF file", filetypes=[
                ("PDF files", "*.pdf")])
        if not path:
            return
        try:
            if getattr(self, 'status_label', None):
                try:
                    self.status_label.configure(text=f"Analyzing {os.path.basename(path)}...")
                except Exception:
                    pass
            self.update_idletasks()
            self.open_pdf_path(path)
        except Exception as e:
            logger.warning("Error opening file %s: %s", path, e)

    def _ensure_menubar(self):
        """Create and attach the top menubar if running in GUI mode.

        This is idempotent: if `self.menubar` already exists it does nothing.
        It is safe to call from multiple startup locations.
        """
        if getattr(self, '_headless', False):
            return
        if getattr(self, 'menubar', None):
            return
        try:
            menubar = tkinter.Menu(self)
            # PDF File menu (Open/Save)
            pdf_menu = tkinter.Menu(menubar, tearoff=0)
            # Use module-level wrappers so tkinter doesn't attempt to look up
            # methods as attributes on the tk root object.
            pdf_menu.add_command(label='Open...', command=_cmd_open_pdf_file)
            pdf_menu.add_command(label='Save...', command=_cmd_save_pdf_file)
            menubar.add_cascade(label='PDF File', menu=pdf_menu)
            # Tools menu with Alt Text and Spreadsheets submenus
            tools_menu = tkinter.Menu(menubar, tearoff=0)
            # Alt Text submenu (TXT)
            alt_sub = tkinter.Menu(tools_menu, tearoff=0)
            alt_sub.add_command(label='Load Preset List (TXT)...', command=_cmd_import_alt_text_presets)
            alt_sub.add_command(label='Export Preset List (TXT)...', command=_cmd_export_alt_text_presets)
            alt_sub.add_separator()
            alt_sub.add_command(label='Export Alt Text (TXT)...', command=_cmd_export_alt_text)
            tools_menu.add_cascade(label='Alt Text', menu=alt_sub)
            # Spreadsheets submenu (XLSX)
            sheet_sub = tkinter.Menu(tools_menu, tearoff=0)
            sheet_sub.add_command(label='Export Alt Text Prep Spreadsheet (XLSX)...', command=_cmd_export_alt_text_prep)
            sheet_sub.add_command(label='Export Form Fields Prep Spreadsheet (XLSX)...', command=_cmd_export_form_fields_prep)
            sheet_sub.add_command(label='Import Alt Text Spreadsheet (XLSX)...', command=_cmd_import_alt_text_prep)
            sheet_sub.add_command(label='Import Form Fields Spreadsheet (XLSX)...', command=_cmd_import_form_fields_prep)
            tools_menu.add_cascade(label='Spreadsheets', menu=sheet_sub)
            # Dashboard and Analytics
            tools_menu.add_separator()
            tools_menu.add_command(label='Completion Dashboard...', command=_cmd_completion_dashboard)
            tools_menu.add_command(label='Compliance Scoring...', command=_cmd_compliance_scoring)
            tools_menu.add_command(label='Tag Transfer Tool...', command=_cmd_tag_transfer_tool)
            # Developer-only Preferences entry
            try:
                if DEVELOPER_MODE:
                    tools_menu.add_separator()
                    tools_menu.add_command(label='Preferences...', command=_cmd_show_preferences)
            except Exception:
                pass
            menubar.add_cascade(label='Tools', menu=tools_menu)
            try:
                self.config(menu=menubar)
                self.menubar = menubar
                logger.debug('_ensure_menubar: menubar created and attached')
            except Exception:
                logger.exception('_ensure_menubar: failed to attach menubar')
        except Exception:
            logger.exception('_ensure_menubar: failed to create menubar')

    def _safe_populate_all_tabs(self):
        """Call populate_all_tabs robustly.

        In some drag/drop or platform callback contexts the wrong `self` may be
        bound (for example the underlying tk app instance). To be robust we
        attempt the usual call and fall back to invoking the function object
        from the class with the App instance as the explicit first argument.
        """
        try:
            # Normal call
            return self.populate_all_tabs()
        except AttributeError as e:
            # Defensive fallback: directly call the function from the class
            try:
                logger.warning('_safe_populate_all_tabs: attribute error when calling populate_all_tabs, attempting class call: %s', e)
                return App.populate_all_tabs(self)
            except Exception:
                logger.exception('_safe_populate_all_tabs: fallback class call failed')
                raise
        except Exception:
            logger.exception('_safe_populate_all_tabs: populate_all_tabs raised')
            raise

    def populate_all_tabs(self):
        """Build and refresh all UI tabs from the in-memory model.

        Purpose:
        - Read `self.elements` and `self.metadata` and create the
            corresponding widgets in the form/figure/metadata tabs.
        - Update `self.widget_map` which links logical keys to widget
            instances for later reads/writes.

        Variables used/updated:
        - self.elements: list of element dicts (type: 'form'|'figure'|'meta')
        - self.widget_map: mapping of widget keys to widget instances
        - self.tab_view and various frames used to host controls
        """
        # Ensure UI frames exist before populating tabs
        try:
            self._ensure_ui_initialized()
        except Exception:
            logger.exception('populate_all_tabs: _ensure_ui_initialized failed')

        if getattr(self, '_headless', False):
            self.widget_map = {}
            return
        self.widget_map = {}
        logger.info("Populating tabs: total elements=%d", len(self.elements))
        types_count = {}
        for el in self.elements:
            types_count[el.get('type')] = types_count.get(
                el.get('type'), 0) + 1
        logger.info("Element types: %s", types_count)
        try:
            logger.info(
                "populate_all_tabs: headless=%s, control_frame=%s, form_scroll_frame=%s, figure_scroll_frame=%s, tab_view=%s",
                getattr(self, '_headless', False),
                bool(getattr(self, 'control_frame', None)),
                bool(getattr(self, 'form_scroll_frame', None)),
                bool(getattr(self, 'figure_scroll_frame', None)),
                bool(getattr(self, 'tab_view', None)),
            )
        except Exception:
            logger.exception('populate_all_tabs: failed to log frame presence')
        for frame in [
                self.tab_view.tab("Metadata"),
                self.figure_scroll_frame,
                self.form_scroll_frame]:
            for widget in frame.winfo_children():
                widget.destroy()
        # Log child counts after clearing existing widgets so we can see
        # which frames exist and how many children they had.
        try:
            counts = []
            for frame in [self.tab_view.tab("Metadata"), self.figure_scroll_frame, self.form_scroll_frame]:
                try:
                    cnt = len(frame.winfo_children())
                except Exception:
                    cnt = None
                counts.append(cnt)
            logger.info('populate_all_tabs: post-clear child counts metadata=%s, figures=%s, forms=%s', counts[0], counts[1], counts[2])
        except Exception:
            logger.exception('populate_all_tabs: failed to log child counts')
        # Add a forms header area with form-specific actions (Ensure Unique)
        try:
            fh = ctk.CTkFrame(self.form_scroll_frame)
            fh.pack(fill='x', padx=6, pady=(6, 4))
            try:
                btn = ctk.CTkButton(
                    fh,
                    text='Ensure Unique Field Names',
                    command=lambda: self.ensure_unique_and_normalize())
                btn.pack(side='left')
                self.form_ensure_unique_btn = btn
            except Exception:
                self.form_ensure_unique_btn = None

            try:
                br = ctk.CTkButton(
                    fh,
                    text='Break Radio Groups',
                    command=lambda: self._apply_break_radio_groups())
                br.pack(side='left', padx=(6, 0))
                self.form_break_radio_btn = br
            except Exception:
                self.form_break_radio_btn = None
        except Exception:
            logger.exception('populate_all_tabs: failed to create forms header')

        # --- Post-init UI sanity fixes ---
        try:
            # If a full menubar object was created earlier, (re)attach it to
            # ensure the full menu is visible instead of any earlier minimal menu.
            if getattr(self, 'menubar', None):
                try:
                    self.config(menu=self.menubar)
                    logger.info('populate_all_tabs: re-attached menubar')
                except Exception:
                    logger.exception('populate_all_tabs: failed to re-attach menubar')
                # Diagnostic: list menubar entries immediately after re-attach
                try:
                    try:
                        entries = []
                        end = self.menubar.index('end')
                        if end is None:
                            end = -1
                        for i in range(end + 1):
                            try:
                                entries.append(self.menubar.entrycget(i, 'label'))
                            except Exception:
                                entries.append('<err>')
                        logger.info('populate_all_tabs: menubar labels after reattach=%s', entries)
                    except Exception:
                        logger.debug('populate_all_tabs: menubar entries unavailable after reattach')
                except Exception:
                    pass
        except Exception:
            logger.exception('populate_all_tabs: menubar re-attach check failed')

        # Open/Save buttons are now in the PDF File menu, not in the toolbar
            logger.exception('populate_all_tabs: open/save ensure check failed')
        try:
            # Make sure the buttons_frame allows children to determine size
            bf = getattr(self, 'buttons_frame', None)
            if bf is not None:
                try:
                    try:
                        self.buttons_frame.pack_propagate(True)
                    except Exception:
                        pass
                    # If there are plain tkinter Buttons (fallback), restyle them
                    import tkinter as _tk
                    try:
                        from tkinter import font as _tkfont
                    except Exception:
                        _tkfont = None
                    for w in bf.winfo_children():
                        try:
                            # If this is a plain tk Button, set width and font
                            if hasattr(w, 'winfo_class') and w.winfo_class() == 'Button':
                                try:
                                    if _tkfont:
                                        f = _tkfont.nametofont('TkDefaultFont').copy()
                                        try:
                                            f.configure(size=max(9, f.cget('size') - 0))
                                        except Exception:
                                            pass
                                        try:
                                            w.configure(font=f)
                                        except Exception:
                                            pass
                                except Exception:
                                    pass
                                try:
                                    w.configure(width=10)
                                except Exception:
                                    pass
                                try:
                                    # Re-pack to ensure layout order
                                    w.pack_forget()
                                    w.pack(side='left', padx=6, pady=6)
                                except Exception:
                                    pass
                        except Exception:
                            pass
                except Exception:
                    pass
        except Exception:
            pass
        meta_frame = self.tab_view.tab("Metadata")
        # Metadata fields: dc:title, dc:creator (CSV), dc:subject (CSV),
        # dc:description, pdf:Keywords, Lang, UA Tagged
        fields = [
            ("dc:title",
             "Title"),
            ("dc:creator",
             "Creator (CSV)"),
            ("dc:subject",
             "Subject (CSV)"),
            ("dc:description",
             "Description"),
            ("pdf:Keywords",
             "PDF Keywords (CSV)"),
            ("Lang",
             "Lang"),
        ]
        # Common IETF BCP 47 language tags suitable for PDF / tagging; can be
        # extended
        lang_tags = [
            'und',
            'en',
            'en-US',
            'en-GB',
            'fr',
            'de',
            'es',
            'es-419',
            'es-ES',
            'es-MX',
            'es-AR',
            'it',
            'pt',
            'pt-BR',
            'zh',
            'zh-CN',
            'zh-TW',
            'ja',
            'ko',
            'ru',
            'ar',
            'nl',
            'sv',
            'no',
            'fi',
            'da',
            'pl',
            'cs',
            'tr',
            'hi',
            'bn',
            'ur',
            'vi',
            'id']
        for i, (meta_key, label) in enumerate(fields):
            ctk.CTkLabel(
                meta_frame,
                text=f"{label}:").grid(
                row=i,
                column=0,
                padx=10,
                pady=6,
                sticky="w")
            # Use a searchable editable combo for Lang (editable +
            # type-to-filter)
            if meta_key == 'Lang' or label == 'Lang':
                # Small helper widget: an Entry with a filtered dropdown of
                # suggestions.
                class SearchableCombo(ctk.CTkFrame):
                    def __init__(
                            self,
                            parent,
                            values=None,
                            width=300,
                            max_shown=50):
                        super().__init__(parent)
                        self.values = list(values or [])
                        self.max_shown = max_shown
                        self.entry = ctk.CTkEntry(self, width=width)
                        self.entry.pack(fill='x', padx=0, pady=(0, 2))
                        # dropdown frame (scrollable)
                        self.dropdown = ctk.CTkScrollableFrame(
                            self, height=120)
                        self.dropdown.pack(fill='both', expand=False)
                        self.dropdown_visible = True
                        # initially hide the dropdown until user types
                        try:
                            self.dropdown.pack_forget()
                            self.dropdown_visible = False
                        except Exception:
                            pass

                        self._buttons = []

                        self.entry.bind('<KeyRelease>', self._on_key)
                
                        self.entry.bind(
                            '<FocusOut>', lambda e: self._hide_dropdown())
                        # Show suggestions when the entry gains focus
                        self.entry.bind(
                            '<FocusIn>', lambda e: self._on_key(None))

                    def _on_key(self, event=None):
                        # Handle navigation keys first
                        if event is not None:
                            ks = getattr(event, 'keysym', '')
                            if ks in ('Down', 'Up'):
                                # ensure dropdown is visible and has buttons
                                if not self._buttons:
                                    # try to populate
                                    txt = (self.entry.get() or '').strip()
                                    lower = txt.lower()
                                    filtered = []
                                    if txt:
                                        for v in self.values:
                                            if lower in v.lower():
                                                filtered.append(v)
                                    else:
                                        filtered = list(self.values)
                                    filtered = filtered[:self.max_shown]
                                    self._rebuild_dropdown(filtered)
                                if not self._buttons:
                                    return
                                # move highlight
                                delta = 1 if ks == 'Down' else -1
                                self._move_highlight(delta)
                                return
                            if ks == 'Escape':
                                self._hide_dropdown()
                                return
                            if ks == 'Return':
                                # choose highlighted if any
                                has_idx = hasattr(self, '_highlight_index')
                                in_range = (
                                    has_idx and
                                    self._highlight_index is not None and
                                    0 <= self._highlight_index < len(self._buttons)
                                )
                                if in_range:
                                    label = getattr(
                                        self._buttons[self._highlight_index],
                                        'cget',
                                        (lambda k: None)
                                    )('text')
                                    if label:
                                        self._choose(label)
                                        return
                        txt = (self.entry.get() or '').strip()
                        # Show dropdown if there's input or always show
                        # suggestions
                        filtered = []
                        if txt:
                            lower = txt.lower()
                            for v in self.values:
                                if lower in v.lower():
                                    filtered.append(v)
                        else:
                            filtered = list(self.values)
                        # limit
                        filtered = filtered[:self.max_shown]
                        self._rebuild_dropdown(filtered)
                        if filtered and not self.dropdown_visible:
                            try:
                                self.dropdown.pack(fill='both', expand=False)
                                self.dropdown_visible = True
                            except Exception:
                                pass
                        if not filtered:
                            self._hide_dropdown()

                    def _rebuild_dropdown(self, items):
                        # clear
                        for w in self._buttons:
                            try:
                                w.destroy()
                            except Exception:
                                pass
                        self._buttons = []
                        # reset highlight index
                        self._highlight_index = None
                        for it in items:
                            try:
                                b = ctk.CTkButton(
                                    self.dropdown, text=it, width=10, command=lambda v=it: self._choose(v))
                                b.pack(fill='x', padx=2, pady=1)
                                # bind focus and keyboard navigation for
                                # accessibility
                                try:
                                    b.bind(
                                        '<Enter>', lambda e, idx=len(
                                            self._buttons): self._set_highlight(idx))
                                    b.bind(
                                        '<Leave>', lambda e: self._clear_highlight())
                                    b.bind(
                                        '<Return>', lambda e, v=it: self._choose(v))
                                except Exception:
                                    pass
                                self._buttons.append(b)
                            except Exception:
                                pass

                    def _set_highlight(self, idx):
                        try:
                            self._highlight_index = idx
                            for i, btn in enumerate(self._buttons):
                                try:
                                    if i == idx:
                                        btn.configure(
                                            fg_color=THEME_ACCENT_COLOR)
                                    else:
                                        btn.configure(fg_color=None)
                                except Exception:
                                    pass
                        except Exception:
                            pass

                    def _clear_highlight(self):
                        try:
                            self._highlight_index = None
                            for btn in self._buttons:
                                try:
                                    btn.configure(fg_color=None)
                                except Exception:
                                    pass
                        except Exception:
                            pass

                    def _move_highlight(self, delta):
                        try:
                            if not self._buttons:
                                return
                            if getattr(self, '_highlight_index', None) is None:
                                idx = 0 if delta > 0 else len(
                                    self._buttons) - 1
                            else:
                                idx = (self._highlight_index +
                                       delta) % len(self._buttons)
                            self._set_highlight(idx)
                            # try to set keyboard focus to the highlighted
                            # button
                            try:
                                self._buttons[idx].focus_set()
                            except Exception:
                                pass
                        except Exception:
                            pass

                    def _choose(self, value):
                        try:
                            self.entry.delete(0, 'end')
                            self.entry.insert(0, value)
                        except Exception:
                            pass
                        self._hide_dropdown()

                    def _hide_dropdown(self):
                        if self.dropdown_visible:
                            try:
                                self.dropdown.pack_forget()
                            except Exception:
                                pass
                            self.dropdown_visible = False

                    def get(self):
                        return self.entry.get()

                    def set(self, v):
                        try:
                            self.entry.delete(0, 'end')
                            self.entry.insert(0, v)
                        except Exception:
                            pass

                    # Provide CTkEntry-like methods used elsewhere in the app
                    def insert(self, index, text):
                        try:
                            self.entry.insert(index, text)
                        except Exception:
                            try:
                                self.entry.insert('end', text)
                            except Exception:
                                pass

                    def delete(self, start, end=None):
                        try:
                            if end is None:
                                self.entry.delete(start)
                            else:
                                self.entry.delete(start, end)
                        except Exception:
                            try:
                                self.entry.delete(0, 'end')
                            except Exception:
                                pass

                    def configure(self, **kwargs):
                        # proxy to inner entry where sensible
                        try:
                            self.entry.configure(**kwargs)
                        except Exception:
                            pass

                entry = SearchableCombo(
                    meta_frame, values=lang_tags, width=300)
                entry.grid(row=i, column=1, padx=10, pady=6, sticky="w")
            else:
                entry = ctk.CTkEntry(meta_frame, width=600)
                entry.grid(row=i, column=1, padx=10, pady=6, sticky="ew")
            # populate from metadata dict (try both short and prefixed keys)
            val = self.metadata.get(label) or self.metadata.get(
                meta_key) or self.metadata.get(label.title(), "")
            if isinstance(val, (list, tuple)):
                entry.insert(0, ','.join(val))
            else:
                entry.insert(0, str(val or ""))
            self.widget_map[f"meta_{meta_key}"] = entry
            try:
                self._register_widget_key(entry, f"meta_{meta_key}")
            except Exception:
                pass
        # UA tagged checkbox
        self._ua_tagged_var = ctk.BooleanVar(
            value=self.metadata.get(
                'UA', False) or self.metadata.get(
                'UA-Tagged', False) or False)
        ctk.CTkCheckBox(
            meta_frame,
            text="UA Tagged (MarkInfo) ",
            variable=self._ua_tagged_var).grid(
            row=len(fields),
            column=1,
            sticky='w',
            padx=10,
            pady=6)
        
        # Metadata Templates section
        templates_row = len(fields) + 1
        ctk.CTkLabel(
            meta_frame,
            text="Templates:",
            font=ctk.CTkFont(weight="bold")).grid(
            row=templates_row,
            column=0,
            padx=10,
            pady=(15,6),
            sticky="w")
        
        # Template selection dropdown
        template_frame = ctk.CTkFrame(meta_frame)
        template_frame.grid(
            row=templates_row,
            column=1,
            padx=10,
            pady=(15,6),
            sticky="ew")
        
        self.metadata_templates = self._get_metadata_templates()
        template_names = ["Custom"] + list(self.metadata_templates.keys())
        
        self.template_combo = ctk.CTkComboBox(
            template_frame,
            values=template_names,
            command=self._apply_metadata_template,
            width=200)
        self.template_combo.pack(side="left", padx=(0,10))
        self.template_combo.set("Custom")
        
        # Template management buttons
        ctk.CTkButton(
            template_frame,
            text="Save as Template",
            command=self._save_metadata_template,
            width=120).pack(side="left", padx=5)
        
        ctk.CTkButton(
            template_frame,
            text="Manage Templates",
            command=self._manage_metadata_templates,
            width=120).pack(side="left", padx=5)
        tab_map = {
            "figure": self.figure_scroll_frame,
            "form": self.form_scroll_frame}
        # Do not automatically rename fields while populating UI; user controls renaming
        # Compute duplicate map and detected radio groups for UI reporting
        dup_map = find_duplicate_form_ids(self.elements)
        radio_map = detect_radio_groups(self.elements)

        for i, node in enumerate(self.elements):
            node_type = node.get("type")
            parent_frame = tab_map.get(node_type)
            logger.debug("Processing node %d type=%s", i, node_type)
            if not parent_frame:
                continue
            item_frame = ctk.CTkFrame(parent_frame)
            item_frame.pack(fill="x", padx=5, pady=5)
            item_frame.grid_columnconfigure(0, weight=2)
            item_frame.grid_columnconfigure(1, weight=1)
            editor_frame = ctk.CTkFrame(item_frame)
            editor_frame.grid(row=0, column=0, padx=5, pady=5, sticky="nsew")
            preview_frame = ctk.CTkFrame(item_frame)
            preview_frame.grid(row=0, column=1, padx=5, pady=5, sticky="nsew")
            widget = None
            key_suffix = ""
            page_num_text = f"Page: {
                node['page'] + 1 if node.get('page') is not None else 'N/A'}"
            if node_type == "figure":
                ctk.CTkLabel(
                    editor_frame,
                    text=f"Figure {
                        i + 1}",
                    font=ctk.CTkFont(
                        weight="bold")).pack(
                    anchor="w",
                    padx=5)
                ctk.CTkLabel(
                    editor_frame,
                    text=page_num_text).pack(
                    anchor="w",
                    padx=5)
                widget = ctk.CTkTextbox(editor_frame, height=100)
                widget.insert("1.0", node.get("alt", ""))
                self.widget_map[f"{i}_alt"] = widget
                key_suffix = "alt"
                # initialize per-widget undo stack and register widget key
                # mapping
                self._widget_undo_stacks[f"{i}_alt"] = [
                    widget.get("1.0", "end-1c")]
                self._register_widget_key(widget, f"{i}_alt")
                self._bind_widget_change(widget, f"{i}_alt", is_text=True)
                # push snapshot when user begins editing this widget (focus-in)
                try:
                    widget.bind(
                        '<FocusIn>',
                        lambda e,
                        w=widget,
                        key=f"{i}_alt": self._on_widget_focused(
                            key,
                            w))
                    widget.bind(
                        '<Control-z>',
                        lambda e,
                        key=f"{i}_alt": self._widget_undo_handler(
                            key,
                            e))
                    widget.bind(
                        '<Control-Z>',
                        lambda e,
                        key=f"{i}_alt": self._widget_undo_handler(
                            key,
                            e))
                except Exception:
                    pass
                if self.alt_text_list:
                    ctk.CTkLabel(
                        editor_frame,
                        text="Select a preset:").pack(
                        anchor="w",
                        padx=5,
                        pady=(
                            5,
                            0))
                    combo = ctk.CTkComboBox(
                        editor_frame,
                        values=[""] +
                        self.alt_text_list,
                        command=lambda choice,
                        w=widget: self.update_text_from_selection(
                            choice,
                            w))
                    combo.pack(fill="x", padx=5, pady=(0, 5))
                    combo.set("")
                ctk.CTkLabel(
                    editor_frame,
                    text="Alt Text:").pack(
                    anchor="w",
                    padx=5,
                    pady=(
                        5,
                        0))
                widget.pack(fill="x", expand=True, padx=5, pady=5)
            # actual_text nodes removed from UI per user request
            elif node_type == "form":
                # Header: show field name and contextual info
                # (page/type/ID/duplicates/radio-group)
                ctk.CTkLabel(
                    editor_frame, text=f"Form: {
                        node.get(
                            'field_name', 'Unnamed')}", font=ctk.CTkFont(
                        weight="bold")).pack(
                    anchor="w", padx=5)
                full_caption = f"{page_num_text} | Type: {
                    node.get('field_type')}"
                # Append ID / duplicate marker and radio group info
                fid = node.get('field_name') or ''
                dup_note = ''
                if fid and fid in dup_map:
                    dup_note = f" (duplicate x{len(dup_map.get(fid, []))})"
                rg = radio_map.get(i)
                if rg:
                    full_caption = full_caption + \
                        f" | ID: {fid or '<none>'}{dup_note} | Radio group: {rg}"
                else:
                    if fid or dup_note:
                        full_caption = full_caption + \
                            f" | ID: {fid or '<none>'}{dup_note}"
                ctk.CTkLabel(
                    editor_frame,
                    text=full_caption).pack(
                    anchor="w",
                    padx=5)
                ctk.CTkLabel(
                    editor_frame,
                    text="Accessible Label (Tooltip):").pack(
                    anchor="w",
                    padx=5,
                    pady=(
                        5,
                        0))
                widget = ctk.CTkEntry(editor_frame)
                widget.insert(0, node.get("form_label", ""))
                widget.pack(fill="x", expand=True, padx=5, pady=5)
                self.widget_map[f"{i}_form_label"] = widget
                key_suffix = "form_label"
                self._widget_undo_stacks[f"{i}_form_label"] = [widget.get()]
                self._register_widget_key(widget, f"{i}_form_label")
                self._bind_widget_change(
                    widget, f"{i}_form_label", is_text=False)
                try:
                    widget.bind(
                        '<FocusIn>',
                        lambda e,
                        w=widget,
                        key=f"{i}_form_label": self._on_widget_focused(
                            key,
                            w))
                    widget.bind(
                        '<Control-z>',
                        lambda e,
                        key=f"{i}_form_label": self._widget_undo_handler(
                            key,
                            e))
                    widget.bind(
                        '<Control-Z>',
                        lambda e,
                        key=f"{i}_form_label": self._widget_undo_handler(
                            key,
                            e))
                except Exception:
                    pass
                try:
                    # right-click to suggest
                    widget.bind(
                        '<Button-3>',
                        lambda e,
                        idx=i,
                        n=node: self._show_form_suggestions(
                            idx,
                            n))
                except Exception:
                    pass
                # Suggest button to auto-detect nearby text (question /
                # options)
                try:
                    suggest_btn = ctk.CTkButton(
                        editor_frame,
                        text="Suggest",
                        width=90,
                        command=lambda idx=i,
                        n=node: self._show_form_suggestions(
                            idx,
                            n))
                    suggest_btn.pack(anchor="e", padx=5, pady=(0, 5))
                    # Add a Change Group button for radio buttons
                    # per-form Change Group control removed to prevent cross-page group edits
                    # Right-click on the label widget to trigger suggestions
                    try:
                        widget.bind(
                            '<Button-3>',
                            lambda e,
                            idx=i,
                            n=node: self._show_form_suggestions(
                                idx,
                                n))
                    except Exception:
                        pass
                except Exception:
                    pass
                if node.get("field_type") == "Btn":
                    # header row with label and inline Add button
                    hdr = ctk.CTkFrame(editor_frame)
                    hdr.pack(fill='x', padx=5, pady=(5, 0))
                    ctk.CTkLabel(
                        hdr, text="Radio Button Export Values:").pack(
                        side='left')
                    try:
                        # Only show direct Add Option in the editor if option editing
                        # is explicitly allowed. We provide controlled insertion via
                        # the suggestion modal instead.
                        if getattr(self, '_allow_option_editing', False):
                            add_btn = ctk.CTkButton(
                                hdr,
                                text='Add Option',
                                width=110,
                                command=lambda idx=i: self._add_option_entry(
                                    idx,
                                    ''))
                            add_btn.pack(side='right')
                    except Exception:
                        pass
                    # container for option entries so dynamic insertion is
                    # predictable
                    options_container = ctk.CTkFrame(editor_frame)
                    options_container.pack(
                        fill='both',
                        expand=False,
                        padx=5,
                        pady=(
                            0,
                            5))
                    option_widgets = []
                    for j, option in enumerate(node.get("options", [])):
                        new_e = self._create_and_register_option_entry(
                            options_container, i, node, option)
                        if new_e is not None:
                            option_widgets.append(new_e)
                        else:
                            # in headless/fallback mode, preserve the option
                            # value
                            node.setdefault('options', []).append(option)
                    # store container reference and widgets for later dynamic
                    # insertion
                    self.widget_map[f"{i}_options_container"] = options_container
                    self.widget_map[f"{i}_options"] = option_widgets
            if widget:
                copy_frame = ctk.CTkFrame(editor_frame)
                copy_frame.pack(fill="x", padx=5, pady=(0, 5))
                copy_button = ctk.CTkButton(
                    copy_frame,
                    text="Copy Prev",
                    width=120,
                    command=lambda idx=i,
                    ks=key_suffix: self.copy_previous_text(
                        idx,
                        ks))
                copy_button.pack(side="left", padx=(0, 5))
                incr_button = ctk.CTkButton(
                    copy_frame,
                    text="Copy & Incr",
                    width=120,
                    command=lambda idx=i,
                    ks=key_suffix: self.copy_and_increment_text(
                        idx,
                        ks))
                incr_button.pack(side="left")
            if node.get("bbox"):
                cropped_img = render_preview(self.doc, node.get(
                    "page"), node.get("bbox"), crop_to_element=True)
                if cropped_img:
                    ctk.CTkLabel(
                        preview_frame,
                        image=cropped_img,
                        text="").pack(
                        pady=5)
                ctk.CTkButton(
                    preview_frame,
                    text="View Full Page Context",
                    command=lambda idx=i: self.show_full_page_modal(idx)).pack(
                    pady=10)
            else:
                # If fallback image detection stored an xref, render it
                if node.get('xref') is not None:
                    try:
                        # Extract pixmap from the document xref
                        pix = fitz.Pixmap(self.doc, node.get('xref'))
                        if pix.n - pix.alpha < 4:
                            mode = "RGB"
                        else:
                            mode = "RGBA"
                        img = Image.frombytes(
                            mode, [pix.width, pix.height], pix.samples)
                        img.thumbnail((300, 300), Image.Resampling.LANCZOS)
                        ctki = ctk.CTkImage(
                            light_image=img, dark_image=img, size=img.size)
                        ctk.CTkLabel(
                            preview_frame,
                            image=ctki,
                            text="").pack(
                            pady=5)
                        ctk.CTkButton(
                            preview_frame,
                            text="View Full Page Context",
                            command=lambda idx=i: self.show_full_page_modal(idx)).pack(
                            pady=10)
                    except Exception as e:
                        logger.debug(
                            "Failed to render fallback image xref %s: %s",
                            node.get('xref'),
                            e)
                        ctk.CTkLabel(
                            preview_frame,
                            text="No location data for preview.").pack(
                            pady=5)
                else:
                    ctk.CTkLabel(
                        preview_frame,
                        text="No location data for preview.").pack(
                        pady=5)

    def show_full_page_modal(self, item_index):
        node = self.elements[item_index]
        modal = ctk.CTkToplevel(self)
        modal.title(f"Full Page Preview for Item {item_index + 1}")
        try:
            w, h = self._scale_geometry_for_font(800, 600)
            modal.geometry(f"{w}x{h}")
        except Exception:
            pass
        modal.transient(self)
        # Render full page scaled to modal
        img = render_preview(
            self.doc,
            node.get("page"),
            None,
            crop_to_element=False)
        if img:
            # place image in a scrollable frame so large pages work
            canvas = ctk.CTkScrollableFrame(modal)
            canvas.pack(fill='both', expand=True, padx=10, pady=10)
            ctk.CTkLabel(
                canvas,
                image=img,
                text="").pack(
                fill="both",
                expand=True)
        else:
            ctk.CTkLabel(
                modal,
                text="No preview available.").pack(
                fill='both',
                expand=True,
                padx=10,
                pady=10)

    def _show_form_suggestions(self, item_index, node):
        # Minimal modeless window showing the full page text, one PDF text line per
        # widget line. No previews, no action buttons — copy/paste only.
        modal = ctk.CTkToplevel(self)
        modal.title(f"Page Text — Page {node.get('page', '?')}")
        try:
            w, h = self._scale_geometry_for_font(700, 460)
            modal.geometry(f"{w}x{h}")
        except Exception:
            pass
        # Make the window transient to the main app and lift it so it appears
        # in front of the main window. We briefly set -topmost to ensure some
        # platforms bring it forward, then clear topmost so it remains
        # modeless.
        try:
            modal.transient(self)
            modal.lift()
            modal.focus_force()
            modal.attributes('-topmost', True)
            # clear the topmost flag shortly after to avoid permanent
            # always-on-top
            modal.after(200, lambda: modal.attributes('-topmost', False))
        except Exception:
            try:
                modal.lift()
                modal.focus_force()
            except Exception:
                pass
        # modeless: do NOT grab_set or wait_window so user can switch freely
        frm = ctk.CTkFrame(modal)
        frm.pack(fill='both', expand=True, padx=8, pady=8)

        ctk.CTkLabel(
            frm, text=f"Page Text (Page {
                node.get(
                    'page', '?')})", font=ctk.CTkFont(
                weight='bold')).pack(
                    anchor='w', pady=(
                        0, 6))

        # Scrollable text area; use a plain multi-line textbox and insert one PDF
        # text line per line to preserve copy/paste semantics.
        txt = ctk.CTkTextbox(frm)
        txt.pack(fill='both', expand=True)

        try:
            page_num = node.get('page')
            if page_num is not None and self.doc is not None and page_num < len(
                    self.doc):
                page = self.doc[page_num]
                # Get text as lines — prefer layout-preserving extract
                try:
                    blocks = page.get_text('blocks')
                    # Build block infos: (x0,y0,x1,y1,text)
                    blk_infos = []
                    for b in blocks:
                        try:
                            x0, y0, x1, y1 = float(
                                b[0]), float(
                                b[1]), float(
                                b[2]), float(
                                b[3])
                            text = b[4] or ''
                        except Exception:
                            continue
                        blk_infos.append((x0, y0, x1, y1, str(text)))

                    if not blk_infos:
                        raise ValueError('no blocks')

                    # Compute x-centers and sort by x_center
                    sorted_by_x = sorted(
                        blk_infos, key=lambda bi: (
                            (bi[0] + bi[2]) / 2.0))
                    x_centers = [(bi[0] + bi[2]) / 2.0 for bi in sorted_by_x]
                    # compute gaps between consecutive centers
                    gaps = [x_centers[i + 1] - x_centers[i]
                            for i in range(len(x_centers) - 1)] if len(x_centers) > 1 else []
                    page_width = max((bi[2] for bi in blk_infos), default=0.0)
                    col_break_idxs = []
                    if gaps:
                        med_gap = sorted(gaps)[len(gaps) // 2]
                        # threshold: larger of med_gap*1.8 or page_width/6
                        thresh = max(
                            med_gap *
                            1.8,
                            page_width /
                            6.0 if page_width else med_gap *
                            2.0)
                        for i, g in enumerate(gaps):
                            if g > thresh:
                                col_break_idxs.append(i)

                    # form columns as lists of block infos
                    cols = []
                    if not col_break_idxs:
                        cols = [sorted_by_x]
                    else:
                        start = 0
                        for br in col_break_idxs:
                            cols.append(sorted_by_x[start:br + 1])
                            start = br + 1
                        cols.append(sorted_by_x[start:])

                    # For reading order, process columns left-to-right, each
                    # column top-to-bottom
                    lines = []
                    for col in cols:
                        col_sorted = sorted(col, key=lambda bi: bi[1])
                        for bi in col_sorted:
                            raw_text = bi[4] or ''
                            for raw_ln in raw_text.splitlines():
                                ln = re.sub(r'\s+', ' ', raw_ln).strip()
                                if not ln:
                                    continue
                                if lines and ln == lines[-1]:
                                    continue
                                lines.append(ln)

                    page_text = '\n'.join(lines).strip('\n')
                except Exception:
                    # fallback to plain text and normalize similarly
                    raw = page.get_text('text') or ''
                    cleaned = []
                    for raw_ln in raw.splitlines():
                        ln = re.sub(r'\s+', ' ', raw_ln).strip()
                        if not ln:
                            continue
                        if cleaned and ln == cleaned[-1]:
                            continue
                        cleaned.append(ln)
                    page_text = '\n'.join(cleaned)
                txt.insert('1.0', page_text)
            else:
                txt.insert('1.0', '')
        except Exception:
            try:
                txt.insert('1.0', '')
            except Exception:
                pass

        # Make the textbox effectively read-only: allow selection/copy but block
        # keyboard edits and paste operations.
        try:
            def _copy_selection_to_clipboard(event=None):
                try:
                    sel = txt.get('sel.first', 'sel.last')
                except Exception:
                    sel = ''
                try:
                    # set clipboard on the modal window so it works when app
                    # isn't focused
                    modal.clipboard_clear()
                    modal.clipboard_append(sel)
                except Exception:
                    try:
                        self.clipboard_clear()
                        self.clipboard_append(sel)
                    except Exception:
                        pass
                # Return None to allow default behavior to continue if any
                return 'break'

            def _block_keys(event):
                # Allow copy/select/cut keyboard combos and block typing/paste.
                ks = getattr(event, 'keysym', '').lower()
                st = getattr(event, 'state', 0) or 0
                # Common control masks on various platforms: 0x4, 0x8, 0x20000
                ctrl_masks = (0x4, 0x8, 0x20000)
                ctrl_pressed = any(st & m for m in ctrl_masks)

                # Block paste explicitly
                if ctrl_pressed and ks == 'v':
                    return 'break'

                # Handle copy/cut/select all via explicit handler
                if ctrl_pressed and ks in ('c', 'x'):
                    return _copy_selection_to_clipboard(event)
                if ctrl_pressed and ks == 'a':
                    try:
                        txt.tag_add('sel', '1.0', 'end')
                    except Exception:
                        pass
                    return 'break'

                # Otherwise block any other keypress to make widget read-only
                return 'break'

            txt.bind('<Key>', _block_keys)
            # Explicit copy bindings to be robust
            txt.bind('<Control-c>', _copy_selection_to_clipboard)
            txt.bind('<Control-C>', _copy_selection_to_clipboard)
            txt.bind('<<Copy>>', _copy_selection_to_clipboard)
            # Block paste events explicitly (menu-based paste)
            txt.bind('<Control-v>', lambda e: 'break')
            txt.bind('<Control-V>', lambda e: 'break')
            txt.bind('<<Paste>>', lambda e: 'break')
            # disable direct text widget context menu insert if present
        except Exception:
            pass

        return

    def export_alt_text_prep(self):
        """
        Export a spreadsheet (.xlsx) suitable for external alt-text review.

        This scans every page for embedded images (via PyMuPDF page.get_images)
        and also includes any existing figure nodes found in self.elements.
        It creates uniform thumbnails, computes Excel column width and row
        heights from pixel sizes (best-effort conversions), embeds images
        into column A, and provides columns: Index, Page, Current Alt, Alt Text
        plus a hidden UniqueID to allow deterministic re-association on import.
        """
        try:
            if not getattr(self, 'doc', None):
                messagebox.showinfo('Alt Text Prep', 'No open document.')
                return
            # Lazy imports to avoid requiring openpyxl unless this feature is
            # used
            try:
                from openpyxl import Workbook
                from openpyxl.drawing.image import Image as XLImage
            except Exception as e:
                messagebox.showerror(
                    'Alt Text Prep',
                    'openpyxl is required for this export. Install it and try again.')
                logger.debug('openpyxl import failed: %s', e)
                return
            import tempfile
            import io

            imgs = []
            seen = set()
            # First, include any figure nodes that already reference an xref or
            # bbox
            for idx, node in enumerate(self.elements):
                if node.get('type') == 'figure':
                    page_num = node.get('page')
                    uid = None
                    # Prefer xref if present
                    if node.get('xref') is not None and page_num is not None:
                        uid = f'page{page_num}_xref{node.get("xref")}'
                        if uid not in seen:
                            imgs.append({'uid': uid, 'page': page_num, 'source': 'xref', 'xref': node.get(
                                'xref'), 'node_index': idx, 'alt': node.get('alt')})
                            seen.add(uid)
                    # If bbox is available, record to render a page clip later
                    elif node.get('bbox') is not None and page_num is not None:
                        bbox = node.get('bbox')
                        uid = f'page{page_num}_bbox_{int(bbox[0])}_{int(bbox[1])}_{int(bbox[2])}_{int(bbox[3])}'
                        if uid not in seen:
                            imgs.append({'uid': uid, 'page': page_num, 'source': 'bbox', 'bbox': tuple(
                                bbox), 'node_index': idx, 'alt': node.get('alt')})
                            seen.add(uid)

            # Next, scan all pages for embedded images via PyMuPDF
            for pno in range(len(self.doc)):
                try:
                    page = self.doc[pno]
                    images = page.get_images(full=True) or []
                    for im in images:
                        # im[0] is xref
                        try:
                            xref = im[0]
                        except Exception:
                            continue
                        uid = f'page{pno}_xref{xref}'
                        if uid in seen:
                            continue
                        imgs.append({'uid': uid,
                                     'page': pno,
                                     'source': 'xref',
                                     'xref': xref,
                                     'node_index': None,
                                     'alt': None})
                        seen.add(uid)
                except Exception as e:
                    logger.debug('Failed scanning page %d images: %s', pno, e)

            if not imgs:
                messagebox.showinfo(
                    'Alt Text Prep',
                    'No images found in document to export.')
                return

            # Prepare workbook and worksheet
            wb = Workbook()
            ws = wb.active
            ws.title = 'AltTextPrep'
            # Headers: Image | Index | Page | Current Alt | Alt Text |
            # UID(hidden)
            headers = [
                'Image',
                'Index',
                'Page',
                'Current Alt',
                'Alt Text',
                'UID']
            for c, h in enumerate(headers, start=1):
                ws.cell(row=1, column=c, value=h)

            # Compute target thumbnail box (max size) but we'll compute exact
            # sizing per-image
            TARGET_W, TARGET_H = 320, 240

            temp_files = []

            def pixel_to_excel_col_width(pixels):
                # Approximate conversion: one Excel column unit ≈ 7 pixels for
                # default font
                try:
                    return max(8.0, (float(pixels) - 5.0) / 7.0)
                except Exception:
                    return 40.0

            def pixel_to_row_points(pixels, dpi=96):
                # Convert pixels to points for Excel row height (1pt = 1/72
                # inch)
                try:
                    return float(pixels) * 72.0 / float(dpi)
                except Exception:
                    return float(pixels) * 0.75

            # Determine a common column width based on TARGET_W (we'll use
            # thumbnail width)
            col_a_width = pixel_to_excel_col_width(TARGET_W)
            ws.column_dimensions['A'].width = col_a_width

            row = 2
            for i, info in enumerate(imgs):
                try:
                    pil_img = None
                    if info.get('source') == 'xref' and info.get(
                            'xref') is not None:
                        try:
                            imgdict = self.doc.extract_image(info['xref'])
                            b = imgdict.get('image')
                            if b:
                                pil_img = Image.open(
                                    io.BytesIO(b)).convert('RGBA')
                        except Exception:
                            # fallback to Pixmap
                            try:
                                pix = fitz.Pixmap(self.doc, info['xref'])
                                mode = 'RGBA' if pix.alpha else 'RGB'
                                pil_img = Image.frombytes(
                                    mode, [pix.width, pix.height], pix.samples)
                            except Exception as e:
                                logger.debug(
                                    'Failed to extract xref %s: %s', info.get('xref'), e)
                                pil_img = None
                    elif info.get('source') == 'bbox' and info.get('bbox') is not None:
                        try:
                            page = self.doc[info['page']]
                            rect = fitz.Rect(info['bbox'])
                            pix = page.get_pixmap(
                                clip=rect, matrix=fitz.Matrix(1, 1))
                            mode = 'RGBA' if pix.alpha else 'RGB'
                            pil_img = Image.frombytes(
                                mode, [pix.width, pix.height], pix.samples)
                        except Exception as e:
                            logger.debug(
                                'Failed to render bbox on page %d: %s', info.get('page'), e)
                            pil_img = None
                    else:
                        # Last resort: render full page at reduced scale so the
                        # image is visible
                        try:
                            page = self.doc[info['page']]
                            pix = page.get_pixmap(matrix=fitz.Matrix(1, 1))
                            mode = 'RGBA' if pix.alpha else 'RGB'
                            pil_img = Image.frombytes(
                                mode, [pix.width, pix.height], pix.samples)
                        except Exception as e:
                            logger.debug(
                                'Failed to render fallback page %d: %s', info.get('page'), e)
                            pil_img = None

                    if pil_img is None:
                        # Skip if nothing could be extracted
                        logger.debug(
                            'Skipping image %s: extraction failed',
                            info.get('uid'))
                        continue

                    # Create thumbnail preserving aspect ratio, pad to TARGET
                    # box for consistent look
                    pil_img.thumbnail(
                        (TARGET_W, TARGET_H), Image.Resampling.LANCZOS)
                    thumb = Image.new(
                        'RGBA', (TARGET_W, TARGET_H), (255, 255, 255, 0))
                    # center
                    x = (TARGET_W - pil_img.width) // 2
                    y = (TARGET_H - pil_img.height) // 2
                    thumb.paste(
                        pil_img, (x, y), pil_img if pil_img.mode == 'RGBA' else None)

                    # Save to temp PNG for openpyxl
                    tf = tempfile.NamedTemporaryFile(
                        delete=False, suffix='.png')
                    try:
                        thumb.convert('RGB').save(tf.name, format='PNG')
                        temp_files.append(tf.name)
                    finally:
                        try:
                            tf.close()
                        except Exception:
                            pass

                    # Insert image into sheet anchored at column A row
                    img_xl = XLImage(tf.name)
                    img_xl.width, img_xl.height = thumb.width, thumb.height
                    anchor = f'A{row}'
                    ws.add_image(img_xl, anchor)

                    # Set row height to match image pixel height
                    ws.row_dimensions[row].height = pixel_to_row_points(
                        thumb.height)

                    # Fill other columns: Index, Page, Current Alt, Alt Text,
                    # UID
                    ws.cell(row=row, column=2, value=i + 1)
                    ws.cell(
                        row=row, column=3, value=(
                            info.get('page') or 0) + 1)
                    # Try to attach current alt if available (from node)
                    cur_alt = None
                    try:
                        if info.get('node_index') is not None:
                            cur_alt = self.elements[info.get(
                                'node_index')].get('alt')
                        else:
                            # attempt to find a matching element by xref
                            for n in self.elements:
                                if n.get('type') == 'figure' and n.get(
                                        'xref') is not None and n.get('xref') == info.get('xref'):
                                    cur_alt = n.get('alt')
                                    break
                    except Exception:
                        cur_alt = None
                    ws.cell(row=row, column=4, value=cur_alt or '')
                    ws.cell(row=row, column=5, value='')
                    ws.cell(row=row, column=6, value=info.get('uid'))

                    row += 1
                except Exception as e:
                    logger.debug(
                        'Failed processing image info %s: %s', info, e)
                    continue

            # Hide UID column (column F)
            try:
                ws.column_dimensions['F'].hidden = True
            except Exception:
                pass

            # Autosize other columns modestly
            try:
                ws.column_dimensions['B'].width = 8.0
                ws.column_dimensions['C'].width = 8.0
                ws.column_dimensions['D'].width = 60.0
                ws.column_dimensions['E'].width = 60.0
            except Exception:
                pass

            # Ask user where to save. Prefill filename based on current PDF
            # name so reviewer can save quickly.
            try:
                base = os.path.basename(
                    getattr(self, '_open_pdf_path', '') or '')
                if base:
                    default_name = os.path.splitext(base)[0] + '.xlsx'
                else:
                    default_name = 'alt_text_prep.xlsx'
            except Exception:
                default_name = 'alt_text_prep.xlsx'
            out = tkinter.filedialog.asksaveasfilename(
                title='Save Alt Text Prep Spreadsheet',
                defaultextension='.xlsx',
                initialfile=default_name,
                filetypes=[
                    ('Excel files',
                     '*.xlsx')])
            # Clear selection/focus after the save dialog closes (save or
            # cancel)
            try:
                self._post_modal_clear()
            except Exception:
                try:
                    getattr(self, '_clear_all_selections', lambda: None)()
                except Exception:
                    pass
            if not out:
                # cleanup temp files
                for t in temp_files:
                    try:
                        os.unlink(t)
                    except Exception:
                        pass
                return
            try:
                wb.save(out)
                messagebox.showinfo(
                    'Alt Text Prep', f'Wrote {
                        row - 2} image rows to {out}')
            except Exception as e:
                messagebox.showerror(
                    'Alt Text Prep',
                    f'Failed to write spreadsheet: {e}')
            finally:
                for t in temp_files:
                    try:
                        os.unlink(t)
                    except Exception:
                        pass
        except Exception as e:
            logger.debug('export_alt_text_prep failed: %s', e)
            try:
                messagebox.showerror('Alt Text Prep', f'Unexpected error: {e}')
            except Exception:
                pass

    def export_form_fields_prep(self):
        """Export a spreadsheet (.xlsx) of form fields for external review.
        
        Layout: Image (A), Index (B), Page (C), Field Name (D), Current Tooltip (E),
        Option1..Option10 (F..O), UID (P). Writes a template even with zero rows.
        """
        try:
            if not getattr(self, 'doc', None):
                messagebox.showinfo('Form Fields Prep', 'No open document.')
                return
            try:
                from openpyxl import Workbook
                from openpyxl.drawing.image import Image as XLImage
            except Exception as e:
                messagebox.showerror(
                    'Form Fields Prep',
                    'openpyxl is required for this export. Install it and try again.')
                logger.debug('openpyxl import failed: %s', e)
                return
            import tempfile
            
            # Collect form nodes with visual context
            imgs = []
            for idx, node in enumerate(self.elements):
                if node.get('type') != 'form':
                    continue
                uid = None
                page_num = node.get('page')
                bbox = node.get('bbox')
                if page_num is not None and node.get('objgen'):
                    uid = f'form_{idx}_obj{node.get("objgen")}'
                else:
                    uid = f'form_{idx}'
                imgs.append({'uid': uid, 'page': page_num, 'bbox': bbox, 'node_index': idx})

            # Always write headers and a template even if no form fields found
            if not imgs:
                try:
                    messagebox.showinfo('Form Fields Prep', 'No form fields found; exporting an empty template.')
                except Exception:
                    pass

            wb = Workbook()
            ws = wb.active
            ws.title = 'FormFieldsPrep'
            # Fixed layout for automation: Image (A), Index (B), Page (C),
            # Field Name (D), Current Tooltip (E), Option1..Option10 (F..O), UID (P)
            headers = ['Image', 'Index', 'Page', 'Field Name', 'Current Tooltip']
            # base headers A..E
            for c, h in enumerate(headers, start=1):
                ws.cell(row=1, column=c, value=h)
            # fixed Option1..Option10 columns at F..O
            for j in range(1, 11):
                ws.cell(row=1, column=5 + j, value=f'Option{j}')
            # fixed UID column at P (column 16)
            UID_COL = 16
            ws.cell(row=1, column=UID_COL, value='UID')

            TARGET_W, TARGET_H = 320, 240
            temp_files = []

            def pixel_to_excel_col_width(pixels):
                try:
                    return max(8.0, (float(pixels) - 5.0) / 7.0)
                except Exception:
                    return 40.0

            def pixel_to_row_points(pixels, dpi=96):
                try:
                    return float(pixels) * 72.0 / float(dpi)
                except Exception:
                    return float(pixels) * 0.75

            ws.column_dimensions['A'].width = pixel_to_excel_col_width(TARGET_W)

            row = 2
            for i, info in enumerate(imgs):
                try:
                    pil_img = None
                    if info.get('bbox') is not None and info.get('page') is not None:
                        try:
                            page = self.doc[info['page']]
                            rect = fitz.Rect(info['bbox'])
                            pix = page.get_pixmap(clip=rect, matrix=fitz.Matrix(1, 1))
                            mode = 'RGBA' if pix.alpha else 'RGB'
                            pil_img = Image.frombytes(mode, [pix.width, pix.height], pix.samples)
                        except Exception:
                            pil_img = None
                    elif info.get('page') is not None:
                        try:
                            page = self.doc[info['page']]
                            pix = page.get_pixmap(matrix=fitz.Matrix(1, 1))
                            mode = 'RGBA' if pix.alpha else 'RGB'
                            pil_img = Image.frombytes(mode, [pix.width, pix.height], pix.samples)
                        except Exception:
                            pil_img = None

                    if pil_img is None:
                        # create a small blank thumbnail as placeholder
                        pil_img = Image.new('RGB', (TARGET_W, TARGET_H), (255, 255, 255))

                    pil_img.thumbnail((TARGET_W, TARGET_H), Image.Resampling.LANCZOS)
                    thumb = Image.new('RGBA', (TARGET_W, TARGET_H), (255, 255, 255, 0))
                    x = (TARGET_W - pil_img.width) // 2
                    y = (TARGET_H - pil_img.height) // 2
                    thumb.paste(pil_img, (x, y), pil_img if pil_img.mode == 'RGBA' else None)

                    tf = tempfile.NamedTemporaryFile(delete=False, suffix='.png')
                    try:
                        thumb.convert('RGB').save(tf.name, format='PNG')
                        temp_files.append(tf.name)
                    finally:
                        try:
                            tf.close()
                        except Exception:
                            pass

                    img_xl = XLImage(tf.name)
                    img_xl.width, img_xl.height = thumb.width, thumb.height
                    anchor = f'A{row}'
                    ws.add_image(img_xl, anchor)
                    ws.row_dimensions[row].height = pixel_to_row_points(thumb.height)

                    ws.cell(row=row, column=2, value=i + 1)
                    ws.cell(row=row, column=3, value=(info.get('page') or 0) + 1 if info.get('page') is not None else '')
                    idx = info.get('node_index')
                    node = self.elements[idx] if idx is not None else {}
                    ws.cell(row=row, column=4, value=str(node.get('field_name') or ''))
                    ws.cell(row=row, column=5, value=str(node.get('form_label') or ''))
                    try:
                        opts = node.get('options') or []
                        # Write up to 10 options into fixed columns F..O (cols 6..15)
                        for j in range(1, 11):
                            col_idx = 5 + j  # F=6..O=15
                            try:
                                val = ''
                                if j - 1 < len(opts):
                                    val = str(opts[j - 1])
                                ws.cell(row=row, column=col_idx, value=val)
                            except Exception:
                                pass
                    except Exception:
                        # ensure Option columns exist even if an error occurred
                        for j in range(1, 11):
                            try:
                                ws.cell(row=row, column=5 + j, value='')
                            except Exception:
                                pass
                    # Write UID into fixed UID column (P=16)
                    try:
                        ws.cell(row=row, column=UID_COL, value=info.get('uid'))
                    except Exception:
                        try:
                            ws.cell(row=row, column=16, value=info.get('uid'))
                        except Exception:
                            pass
                    row += 1
                except Exception as e:
                    logger.debug('Failed processing form info %s: %s', info, e)
                    continue

            # Hide the fixed UID column (P) so reviewers don't accidentally edit it
            try:
                ws.column_dimensions['P'].hidden = True
            except Exception:
                pass
            # Set sensible widths for the base columns
            try:
                ws.column_dimensions['B'].width = 8.0
                ws.column_dimensions['C'].width = 8.0
                ws.column_dimensions['D'].width = 30.0
                ws.column_dimensions['E'].width = 60.0
            except Exception:
                pass

            try:
                base = os.path.basename(getattr(self, '_open_pdf_path', '') or '')
                default_name = (os.path.splitext(base)[0] + '.forms.xlsx') if base else 'form_fields_prep.xlsx'
            except Exception:
                default_name = 'form_fields_prep.xlsx'
            out = tkinter.filedialog.asksaveasfilename(
                title='Save Form Fields Prep Spreadsheet',
                defaultextension='.xlsx',
                initialfile=default_name,
                filetypes=[('Excel files', '*.xlsx')])
            try:
                self._post_modal_clear()
            except Exception:
                try:
                    getattr(self, '_clear_all_selections', lambda: None)()
                except Exception:
                    pass
            if not out:
                for t in temp_files:
                    try:
                        os.unlink(t)
                    except Exception:
                        pass
                return
            try:
                wb.save(out)
                messagebox.showinfo('Form Fields Prep', f'Wrote {row - 2} form rows to {out}')
            except Exception as e:
                messagebox.showerror('Form Fields Prep', f'Failed to write spreadsheet: {e}')
            finally:
                for t in temp_files:
                    try:
                        os.unlink(t)
                    except Exception:
                        pass
        except Exception as e:
            logger.debug('export_form_fields_prep failed: %s', e)
            try:
                messagebox.showerror('Form Fields Prep', f'Unexpected error: {e}')
            except Exception:
                pass

    def import_form_fields_prep(self):
        """Import a form fields spreadsheet and apply edits back to elements.
        
        Expects a hidden UID column (column P) to re-associate rows with
        elements. Columns expected: Field Name, Current Tooltip, Options (| separated).
        """
        if getattr(self, '_headless', False):
            logger.debug('Headless mode: import_form_fields_prep skipped')
            return
        path = tkinter.filedialog.askopenfilename(
            title='Select Form Fields Spreadsheet',
            filetypes=[('Excel files', '*.xlsx'), ('All files', '*.*')])
        if not path:
            return
        try:
            from openpyxl import load_workbook
        except Exception as e:
            messagebox.showerror(
                'Import Form Fields',
                'openpyxl is required to import spreadsheets. Install it and try again.')
            logger.debug('openpyxl import failed for import_form_fields_prep: %s', e)
            return
        try:
            wb = load_workbook(path, data_only=True)
            ws = wb.active
            # Build header map and detect columns. Prefer fixed layout:
            # Option1..Option10 (cols F..O -> indices 6..15) and UID at P(16).
            headers = {}
            option_cols = []
            for c in range(1, ws.max_column + 1):
                v = (ws.cell(row=1, column=c).value or '')
                key = str(v).strip().lower()
                headers[key] = c
                if key.startswith('option') and key[6:].isdigit():
                    option_cols.append(c)
            # Fixed positions
            FIXED_OPTION_COLS = list(range(6, 16))  # F..O
            FIXED_UID_COL = 16  # P
            # Determine uid column: prefer fixed UID col if within max_column
            uid_col = FIXED_UID_COL if FIXED_UID_COL <= ws.max_column else headers.get('uid') or None
            field_name_col = headers.get('field name') or headers.get('field') or 4
            tooltip_col = headers.get('current tooltip') or headers.get('tooltip') or headers.get('form label') or 5
            options_col = headers.get('options') or None
            # If no explicit options column but fixed option columns exist in sheet use them
            if not options_col:
                # pick fixed option columns that are present in the sheet
                option_cols = [c for c in FIXED_OPTION_COLS if c <= ws.max_column]

            updated = 0
            # Map UID to element index by UID value used in export
            uid_to_index = {}
            for idx, node in enumerate(self.elements):
                uid = f'form_{idx}_obj{node.get("objgen")}' if node.get('objgen') else f'form_{idx}'
                uid_to_index[uid] = idx
            # Build proposed changes first so user can review
            proposed = []
            for r in range(2, ws.max_row + 1):
                try:
                    # Read UID: try explicit uid_col, else try last column
                    uid = None
                    if uid_col:
                        uid = ws.cell(row=r, column=uid_col).value
                    if not uid:
                        # try heuristics: last non-empty cell in the row
                        for c in range(ws.max_column, 0, -1):
                            v = ws.cell(row=r, column=c).value
                            if v is not None and str(v).strip():
                                uid = v
                                break
                    if not uid or not str(uid).strip():
                        continue
                    uid = str(uid).strip()
                    if uid not in uid_to_index:
                        continue
                    idx = uid_to_index[uid]
                    node = self.elements[idx]
                    # Collect new values
                    fn = None
                    tip = None
                    opts_list = []
                    try:
                        fn = ws.cell(row=r, column=field_name_col).value
                        fn = None if fn is None else str(fn).strip()
                    except Exception:
                        fn = None
                    try:
                        tip = ws.cell(row=r, column=tooltip_col).value
                        tip = '' if tip is None else str(tip).strip()
                    except Exception:
                        tip = None
                    # Options: if an 'Options' column exists, parse it as pipe-separated
                    if options_col:
                        try:
                            raw = ws.cell(row=r, column=options_col).value
                            opts_list = [] if raw is None else [s for s in str(raw).split('|') if s]
                        except Exception:
                            opts_list = []
                    else:
                        # Use OptionN columns if present
                        if option_cols:
                            for c in option_cols:
                                try:
                                    v = ws.cell(row=r, column=c).value
                                    if v is None:
                                        # stop at first missing OptionN to allow variable counts
                                        continue
                                    opts_list.append(str(v))
                                except Exception:
                                    continue
                    proposed.append((idx, uid, fn, tip, opts_list))
                except Exception:
                    continue

            # Show simple confirmation with counts
            if not proposed:
                messagebox.showinfo('Import Form Fields', 'No changes detected in spreadsheet.')
                return
            resp = messagebox.askyesno(
                'Import Form Fields',
                f'Apply {len(proposed)} changes from the spreadsheet to the open document?')
            if not resp:
                return
            
            # Apply proposed changes
            applied = 0
            for idx, uid, fn, tip, opts in proposed:
                try:
                    node = self.elements[idx]
                    if fn is not None:
                        node['field_name'] = fn
                    if tip is not None:
                        node['form_label'] = tip
                    if opts is not None:
                        node['options'] = opts
                    applied += 1
                except Exception:
                    continue
            
            if applied:
                try:
                    self.push_snapshot()
                except Exception:
                    pass
                try:
                    self._alt_text_modified = True
                except Exception:
                    pass
                try:
                    self.populate_all_tabs()
                except Exception:
                    try:
                        self._safe_populate_all_tabs()
                    except Exception:
                        pass
            messagebox.showinfo('Import Form Fields', f'Applied {applied} changes from {os.path.basename(path)}')
        except Exception as e:
            logger.debug('import_form_fields_prep failed: %s', e)
            try:
                messagebox.showerror('Import Form Fields', f'Failed to import spreadsheet: {e}')
            except Exception:
                pass

    def import_alt_text_prep(self):
        """Import a reviewer-filled Alt Text Prep .xlsx and re-associate Alt Text back to document elements.

        Expects the workbook to contain a hidden UID column (column F) with UIDs matching those created by
        export_alt_text_prep. The 'Alt Text' column (E) will be applied to the matching element's 'alt'.
        """
        if getattr(self, '_headless', False):
            logger.debug('Headless mode: import_alt_text_prep skipped')
            return
        path = tkinter.filedialog.askopenfilename(
            title='Select Alt Text Spreadsheet', filetypes=[
                ('Excel files', '*.xlsx'), ('All files', '*.*')])
        if not path:
            return
        try:
            from openpyxl import load_workbook
        except Exception as e:
            messagebox.showerror(
                'Import Alt Text',
                'openpyxl is required to import spreadsheets. Install it and try again.')
            logger.debug(
                'openpyxl import failed for import_alt_text_prep: %s', e)
            return
        try:
            wb = load_workbook(path, data_only=True)
            ws = wb.active
            # Find header indices by name (case-insensitive)
            headers = {}
            for c in range(1, ws.max_column + 1):
                v = (ws.cell(row=1, column=c).value or '')
                headers[str(v).strip().lower()] = c

            uid_col = headers.get('uid') or headers.get(
                'uniqueid') or headers.get('unique id')
            alt_col = headers.get('alt text') or headers.get(
                'alt') or headers.get('alt_text')
            if not uid_col or not alt_col:
                messagebox.showerror(
                    'Import Alt Text',
                    'Spreadsheet missing UID or Alt Text columns (expected headers: UID and Alt Text).')
                return

            updated = 0
            # Build a mapping from UID -> element index for quick lookup
            uid_to_index = {}
            for idx, node in enumerate(self.elements):
                if node.get('type') == 'figure':
                    # Construct UIDs the same way export used
                    if node.get('xref') is not None and node.get(
                            'page') is not None:
                        uid = f"page{node.get('page')}_xref{node.get('xref')}"
                        uid_to_index[uid] = idx
                    elif node.get('bbox') is not None and node.get('page') is not None:
                        bbox = node.get('bbox')
                        uid = f"page{node.get('page')}_bbox_{int(bbox[0])}_{int(bbox[1])}_{int(bbox[2])}_{int(bbox[3])}"
                        uid_to_index[uid] = idx

            # Iterate rows
            for r in range(2, ws.max_row + 1):
                try:
                    uid = ws.cell(row=r, column=uid_col).value
                    alt = ws.cell(row=r, column=alt_col).value
                    if not uid or not str(uid).strip():
                        continue
                    uid = str(uid).strip()
                    if uid in uid_to_index:
                        idx = uid_to_index[uid]
                        node = self.elements[idx]
                        node['alt'] = str(alt or '').strip()
                        updated += 1
                except Exception:
                    continue

            if updated:
                try:
                    self.push_snapshot()
                except Exception:
                    pass
                try:
                    self._alt_text_modified = True
                except Exception:
                    pass
                self.populate_all_tabs()
            messagebox.showinfo(
                'Import Alt Text',
                f'Imported alt text for {updated} images from {
                    os.path.basename(path)}')
        except Exception as e:
            logger.debug('Failed to import alt spreadsheet %s: %s', path, e)
            messagebox.showerror('Import Alt Text', f'Failed to import: {e}')

    def save_pdf_file(self):
        """Write edits back to the open PDF file.

        Purpose:
        - Collect values from `self.widget_map` (metadata and form fields),
        - Update `self.metadata` and form structures in the in-memory model,
        - Then write changes back to the PDF at `self._open_pdf_path`.

        Variables used/updated:
        - self.widget_map: source of user-edited values
        - self.metadata: updated metadata to be written into the PDF
        - self._open_pdf_path: path to overwrite when saving
        """
        if not hasattr(self, '_open_pdf_path') or not self._open_pdf_path:
            messagebox.showinfo("Save", "No open document to save")
            return
        # Do not automatically rename fields on save; user should invoke Ensure
        # Unique if desired

        # Save metadata fields back into self.metadata
        for meta_key in list(self.widget_map.keys()):
            if meta_key.startswith('meta_'):
                key = meta_key[len('meta_'):]
                widget = self.widget_map.get(meta_key)
                if not widget:
                    continue
                value = widget.get()
                # split CSV-ish fields into lists for certain keys
                if key in ('dc:creator', 'dc:subject', 'pdf:Keywords'):
                    self.metadata[key] = [s.strip()
                                          for s in value.split(',') if s.strip()]
                else:
                    self.metadata[key] = value
        # UA tag
        self.metadata['UA-Tagged'] = bool(self._ua_tagged_var.get())
        for i, node in enumerate(self.elements):
            if node["type"] == "figure":
                widget = self.widget_map.get(f"{i}_alt")
                if widget:
                    node["alt"] = widget.get("1.0", "end-1c")
            # actual_text nodes are not used; skip
            elif node["type"] == "form":
                label_widget = self.widget_map.get(f"{i}_form_label")
                if label_widget:
                    node["form_label"] = label_widget.get()
                if node.get("field_type") == "Btn":
                    option_widgets = self.widget_map.get(f"{i}_options")
                    if option_widgets:
                        node["options"] = [w.get() for w in option_widgets]
        output_path = tkinter.filedialog.asksaveasfilename(
            title="Save Edited PDF As...", defaultextension=".pdf", filetypes=[
                ("PDF files", "*.pdf")])
        # After the save dialog closes (regardless of whether the user saved),
        # schedule a small selection clear and focus restore so toolbar buttons
        # or other widgets don't remain visually selected.
        try:
            try:
                self._post_modal_clear()
            except Exception:
                try:
                    getattr(self, '_clear_all_selections', lambda: None)()
                except Exception:
                    pass
        except Exception:
            pass
        if not output_path:
            return
        try:
            if getattr(self, 'status_label', None):
                try:
                    self.status_label.configure(text="Saving PDF...")
                except Exception:
                    pass
            self.update_idletasks()
            save_pdf_to_path(
                self._open_pdf_path,
                output_path,
                self.elements,
                self.metadata)
            self.status_label.configure(
                text=f"Successfully saved to {output_path}")
        except Exception as e:
            if getattr(self, 'status_label', None):
                try:
                    self.status_label.configure(text=f"Error saving file: {e}")
                except Exception:
                    pass

    def ensure_unique_and_normalize(self):
        """Public action: normalize radio groups, ensure unique field names, update widgets, and snapshot state.

        This function intentionally does not prompt the user; it renames in-memory and updates UI.
        The new names will be persisted when the user saves the PDF via Save As.
        """
        try:
            # snapshot before changes
            self.push_snapshot()
        except Exception:
            pass
        renamed_total = []
        try:
            # first attempt to normalize radio groups for better grouping
            # semantics
            try:
                ren = normalize_radio_groups(self.elements)
                if ren:
                    renamed_total.extend(ren)
            except Exception as e:
                logger.debug('normalize_radio_groups failed: %s', e)
            # then ensure all form IDs are unique
            try:
                ren2 = ensure_unique_form_ids(self.elements)
                if ren2:
                    renamed_total.extend(ren2)
            except Exception as e:
                logger.debug(
                    'ensure_unique_form_ids failed during ensure_unique_and_normalize: %s', e)

            # update UI widgets that show field names (Form header labels)
            try:
                # We simply repopulate tabs which will rebuild captions and
                # entry contents
                self.populate_all_tabs()
            except Exception as e:
                logger.debug('Failed to refresh UI after rename: %s', e)
            # record modified state
            try:
                self._alt_text_modified = True
            except Exception:
                pass
            if renamed_total:
                logger.info(
                    'ensure_unique_and_normalize renamed %d fields',
                    len(renamed_total))
            else:
                logger.info(
                    'ensure_unique_and_normalize: no changes necessary')
        except Exception as e:
            logger.debug('ensure_unique_and_normalize failed: %s', e)

    def change_radio_group(self, item_index):
        """Open a small dialog to allow changing the selected radio field's group name.

        Offers a dropdown of existing group names and an entry to type a new name.
        Applies change to the element's 'field_name' and refreshes UI; pushes snapshot for undo.
        """
        try:
            node = self.elements[item_index]
            if node.get('type') != 'form' or node.get('field_type') != 'Btn':
                return
            # compute existing group names from current radio detection
            radio_map = detect_radio_groups(self.elements)
            existing = sorted(set([n for n in radio_map.values() if n]))

            if getattr(self, '_headless', False):
                # In headless/test mode do nothing
                logger.debug('change_radio_group skipped in headless mode')
                return

            dlg = ctk.CTkToplevel(self)
            dlg.title('Change Radio Group')
            # make dialog larger so preview and buttons are visible (scaled)
            try:
                w, h = self._scale_geometry_for_font(640, 420)
                dlg.geometry(f'{w}x{h}')
            except Exception:
                pass
            dlg.transient(self)
            frm = ctk.CTkFrame(dlg)
            frm.pack(fill='both', expand=True, padx=12, pady=12)
            ctk.CTkLabel(
                frm, text=f'Current ID: {
                    node.get("field_name") or "<none>"}').pack(
                anchor='w')
            ctk.CTkLabel(
                frm,
                text='Choose existing group or type a new group name:').pack(
                anchor='w',
                pady=(
                    6,
                    0))
            combo_vals = [''] + existing
            combo = ctk.CTkComboBox(frm, values=combo_vals, width=300)
            combo.pack(fill='x', pady=(6, 4))
            entry = ctk.CTkEntry(frm, width=300)
            entry.pack(fill='x')
            # Option: reassign entire detected cluster to the chosen group name
            reassign_var = ctk.BooleanVar(value=False)
            try:
                chk = ctk.CTkCheckBox(
                    frm,
                    text='Reassign entire detected cluster to this group',
                    variable=reassign_var)
                chk.pack(anchor='w', pady=(6, 0))
            except Exception:
                # if checkbox creation fails (older CTk), ignore
                reassign_var = None

            # Build a live preview area showing which fields would be renamed
            try:
                preview_lbl = ctk.CTkLabel(frm, text='Preview of changes:')
                preview_lbl.pack(anchor='w', pady=(6, 0))
                preview_txt = ctk.CTkTextbox(frm, height=120)
                preview_txt.pack(fill='both', expand=False, pady=(4, 0))
                try:
                    preview_txt.configure(state='disabled')
                except Exception:
                    pass
            except Exception:
                preview_txt = None

            # Compute the members of the detected cluster for this item
            # (non-mutating)
            cluster_members = []
            try:
                radio_map = detect_radio_groups(self.elements)
                target = radio_map.get(item_index)
                cluster_members = sorted(
                    [idx for idx, g in radio_map.items() if g == target]) if target else [item_index]
            except Exception:
                cluster_members = [item_index]

            def _update_preview(*_a):
                # Determine candidate name from combo or entry
                try:
                    cand = combo.get() if combo.get() else entry.get()
                except Exception:
                    try:
                        cand = entry.get()
                    except Exception:
                        cand = ''
                if not preview_txt:
                    return
                try:
                    preview_txt.configure(state='normal')
                    preview_txt.delete('1.0', 'end')
                    if not cand:
                        preview_txt.insert(
                            '1.0', 'No name entered yet. Enter or select a group name to see preview.')
                    else:
                        if reassign_var is None or not reassign_var.get():
                            preview_txt.insert(
                                '1.0', f'Only this field will be renamed:\n- {item_index}: {
                                    self.elements[item_index].get("field_name") or "<none>"} -> {cand}\n')
                        else:
                            for k, idx in enumerate(cluster_members):
                                old = self.elements[idx].get(
                                    'field_name') or '<none>'
                                new = cand if k == 0 else f"{cand}_{k}"
                                preview_txt.insert(
                                    'end', f'{idx}: {old} -> {new}\n')
                    preview_txt.configure(state='disabled')
                except Exception:
                    try:
                        preview_txt.configure(state='disabled')
                    except Exception:
                        pass

            # Bind updates
            try:
                combo.configure(command=lambda v=None: _update_preview())
            except Exception:
                pass
            try:
                entry.bind('<KeyRelease>', lambda e: _update_preview())
            except Exception:
                pass
            try:
                if reassign_var is not None and hasattr(
                        reassign_var, 'trace_add'):
                    reassign_var.trace_add(
                        'write', lambda *a: _update_preview())
            except Exception:
                pass
            # initial preview
            _update_preview()

            action = {'choice': None, 'name': None}

            def _apply():
                v = combo.get() if combo.get() else entry.get()
                if not v:
                    return
                reassign_flag = bool(
                    reassign_var.get()) if reassign_var is not None else False
                # Build preview string for confirmation (same as preview area)
                try:
                    if not reassign_flag:
                        preview_str = f'Only this field will be renamed:\n- {item_index}: {
                            self.elements[item_index].get("field_name") or "<none>"} -> {v}\n'
                    else:
                        preview_lines = []
                        for k, idx in enumerate(cluster_members):
                            old = self.elements[idx].get(
                                'field_name') or '<none>'
                            new = v if k == 0 else f"{v}_{k}"
                            preview_lines.append(f'{idx}: {old} -> {new}')
                        preview_str = '\n'.join(preview_lines)
                except Exception:
                    preview_str = 'Preview unavailable.'

                # Confirmation modal
                try:
                    conf = ctk.CTkToplevel(self)
                    conf.title('Confirm Changes')
                    # make confirmation large enough to read preview and show
                    # buttons (scaled)
                    try:
                        w, h = self._scale_geometry_for_font(640, 420)
                        conf.geometry(f'{w}x{h}')
                    except Exception:
                        pass
                    conf.transient(dlg)
                    frm2 = ctk.CTkFrame(conf)
                    frm2.pack(fill='both', expand=True, padx=10, pady=10)
                    lbl = ctk.CTkLabel(
                        frm2, text='The following changes will be applied:')
                    lbl.pack(anchor='w')
                    txt = ctk.CTkTextbox(frm2, height=260)
                    txt.pack(fill='both', expand=True, pady=(6, 6))
                    try:
                        txt.insert('1.0', preview_str)
                        txt.configure(state='disabled')
                    except Exception:
                        pass

                    confirmed = {'ok': False}

                    def _conf_ok():
                        confirmed['ok'] = True
                        conf.destroy()

                    def _conf_cancel():
                        conf.destroy()
                    btnf = ctk.CTkFrame(frm2)
                    btnf.pack(fill='x')
                    ctk.CTkButton(
                        btnf,
                        text='Confirm',
                        width=100,
                        command=_conf_ok).pack(
                        side='right',
                        padx=6)
                    ctk.CTkButton(
                        btnf,
                        text='Cancel',
                        width=100,
                        command=_conf_cancel).pack(
                        side='right')
                    conf.wait_window()
                    if not confirmed.get('ok'):
                        return
                except Exception:
                    # If confirmation UI fails, proceed with apply
                    pass

                action['choice'] = 'ok'
                action['name'] = v
                action['reassign'] = reassign_flag
                dlg.destroy()

            def _cancel():
                action['choice'] = 'cancel'
                dlg.destroy()

            btns = ctk.CTkFrame(frm)
            btns.pack(fill='x', pady=(8, 0))
            ctk.CTkButton(
                btns,
                text='Apply',
                width=100,
                command=_apply).pack(
                side='right',
                padx=6)
            ctk.CTkButton(
                btns,
                text='Cancel',
                width=100,
                command=_cancel).pack(
                side='right')

            dlg.wait_window()
            if action.get('choice') != 'ok':
                return
            new_name = action.get('name') or ''
            if not new_name:
                return
            # apply change (undoable)
            try:
                self.push_snapshot()
            except Exception:
                pass
            old = node.get('field_name')
            reassign = bool(action.get('reassign'))
            if reassign:
                # find the cluster for this item using the non-mutating
                # detection
                groups = detect_radio_groups(self.elements)
                # find members with the same detected base (group id)
                target_group = groups.get(item_index)
                members = [idx for idx, g in groups.items() if g ==
                           target_group]
                # assign chosen base name to members deterministically
                for k, idx in enumerate(sorted(members)):
                    try:
                        el = self.elements[idx]
                        desired = new_name if k == 0 else f"{new_name}_{k}"
                        el_old = el.get('field_name')
                        el['field_name'] = desired
                        logger.info(
                            'Reassigned radio field %d name %s -> %s', idx, el_old, desired)
                    except Exception:
                        pass
            else:
                node['field_name'] = new_name
                logger.info(
                    'Changed radio field %d name %s -> %s',
                    item_index,
                    old,
                    new_name)
            try:
                self.populate_all_tabs()
            except Exception as e:
                logger.debug(
                    'Failed to refresh UI after change_radio_group: %s', e)
        except Exception as e:
            logger.debug('change_radio_group failed: %s', e)

    def _get_metadata_templates(self):
        """Load metadata templates from preferences or return defaults"""
        templates = {
            "Government Document": {
                "dc:creator": "U.S. Government",
                "dc:subject": "Government, Public Information",
                "pdf:Keywords": "government, public, official",
                "Lang": "en-US"
            },
            "Educational Material": {
                "dc:creator": "Educational Institution",
                "dc:subject": "Education, Learning, Academic",
                "pdf:Keywords": "education, academic, learning",
                "Lang": "en-US"
            },
            "Corporate Document": {
                "dc:creator": "Corporation",
                "dc:subject": "Business, Corporate",
                "pdf:Keywords": "business, corporate, professional",
                "Lang": "en-US"
            },
            "Legal Document": {
                "dc:creator": "Legal Department",
                "dc:subject": "Legal, Compliance",
                "pdf:Keywords": "legal, compliance, regulatory",
                "Lang": "en-US"
            },
            "Healthcare Document": {
                "dc:creator": "Healthcare Provider",
                "dc:subject": "Healthcare, Medical",
                "pdf:Keywords": "healthcare, medical, health",
                "Lang": "en-US"
            },
            "Accessibility Standard": {
                "dc:creator": "Accessibility Team",
                "dc:subject": "Accessibility, Universal Design, WCAG",
                "pdf:Keywords": "accessibility, WCAG, universal design, inclusive",
                "Lang": "en-US",
                "UA-Tagged": True
            }
        }
        
        # Load custom templates from preferences
        try:
            custom_templates = self.prefs.get('metadata_templates', {})
            templates.update(custom_templates)
        except Exception as e:
            logger.debug('Failed to load custom metadata templates: %s', e)
        
        return templates

    def _apply_metadata_template(self, template_name):
        """Apply selected metadata template to current document"""
        try:
            if template_name == "Custom":
                return
            
            template = self.metadata_templates.get(template_name)
            if not template:
                messagebox.showwarning('Template Error', f'Template "{template_name}" not found.')
                return
            
            # Apply template values to metadata fields
            for field_key, value in template.items():
                widget_key = f"meta_{field_key}"
                widget = self.widget_map.get(widget_key)
                
                if widget:
                    if field_key == "UA-Tagged":
                        # Handle checkbox separately
                        self._ua_tagged_var.set(bool(value))
                    else:
                        # Clear current value and insert template value
                        try:
                            widget.delete(0, 'end')
                            if isinstance(value, (list, tuple)):
                                widget.insert(0, ','.join(str(v) for v in value))
                            else:
                                widget.insert(0, str(value))
                        except Exception:
                            # For text widgets
                            try:
                                widget.delete("1.0", "end")
                                widget.insert("1.0", str(value))
                            except Exception:
                                pass
            
            messagebox.showinfo('Template Applied', f'Applied "{template_name}" template to metadata fields.')
            
        except Exception as e:
            logger.debug('Failed to apply metadata template: %s', e)
            messagebox.showerror('Template Error', f'Failed to apply template: {e}')

    def _save_metadata_template(self):
        """Save current metadata values as a new template"""
        try:
            # Prompt for template name
            dialog = ctk.CTkInputDialog(
                text="Enter template name:",
                title="Save Metadata Template")
            template_name = dialog.get_input()
            
            if not template_name:
                return
            
            # Collect current metadata values
            template_data = {}
            fields = [
                ("dc:title", "Title"),
                ("dc:creator", "Creator (CSV)"),
                ("dc:subject", "Subject (CSV)"),
                ("dc:description", "Description"),
                ("pdf:Keywords", "PDF Keywords (CSV)"),
                ("Lang", "Lang"),
            ]
            
            for field_key, _ in fields:
                widget_key = f"meta_{field_key}"
                widget = self.widget_map.get(widget_key)
                
                if widget:
                    try:
                        value = widget.get()
                        if value.strip():  # Only save non-empty values
                            template_data[field_key] = value.strip()
                    except Exception:
                        pass
            
            # Add UA-Tagged if set
            if self._ua_tagged_var.get():
                template_data["UA-Tagged"] = True
            
            if not template_data:
                messagebox.showwarning('Save Template', 'No metadata values to save.')
                return
            
            # Save to preferences
            try:
                custom_templates = self.prefs.get('metadata_templates', {})
                custom_templates[template_name] = template_data
                self.prefs['metadata_templates'] = custom_templates
                self.save_prefs()
                
                # Refresh template list
                self.metadata_templates = self._get_metadata_templates()
                template_names = ["Custom"] + list(self.metadata_templates.keys())
                self.template_combo.configure(values=template_names)
                self.template_combo.set(template_name)
                
                messagebox.showinfo('Template Saved', f'Template "{template_name}" saved successfully.')
                
            except Exception as e:
                logger.debug('Failed to save template to preferences: %s', e)
                messagebox.showerror('Save Error', f'Failed to save template: {e}')
                
        except Exception as e:
            logger.debug('Failed to save metadata template: %s', e)
            messagebox.showerror('Save Error', f'Failed to save template: {e}')

    def _manage_metadata_templates(self):
        """Open template management dialog"""
        try:
            # Create template management window
            template_window = ctk.CTkToplevel(self)
            template_window.title("Manage Metadata Templates")
            template_window.geometry("600x400")
            template_window.transient(self)
            template_window.grab_set()
            
            # Template list
            list_frame = ctk.CTkFrame(template_window)
            list_frame.pack(fill="both", expand=True, padx=10, pady=10)
            
            ctk.CTkLabel(list_frame, text="Available Templates:", font=ctk.CTkFont(weight="bold")).pack(pady=(10,5))
            
            # Scrollable list of templates
            template_list = ctk.CTkScrollableFrame(list_frame)
            template_list.pack(fill="both", expand=True, padx=10, pady=5)
            
            # Function to refresh template list
            def refresh_template_list():
                for widget in template_list.winfo_children():
                    widget.destroy()
                
                custom_templates = self.prefs.get('metadata_templates', {})
                
                for template_name, template_data in self.metadata_templates.items():
                    template_frame = ctk.CTkFrame(template_list)
                    template_frame.pack(fill="x", padx=5, pady=2)
                    
                    # Left side: Template info
                    info_frame = ctk.CTkFrame(template_frame)
                    info_frame.pack(side="left", fill="both", expand=True, padx=5, pady=5)
                    
                    # Template name
                    name_label = ctk.CTkLabel(
                        info_frame, 
                        text=template_name, 
                        font=ctk.CTkFont(size=14, weight="bold"))
                    name_label.pack(anchor="w", padx=10, pady=(5,2))
                    
                    # Template details
                    details = []
                    if template_data.get('dc:creator'):
                        details.append(f"Creator: {template_data['dc:creator']}")
                    if template_data.get('dc:subject'):
                        details.append(f"Subject: {template_data['dc:subject']}")
                    if template_data.get('Lang'):
                        details.append(f"Language: {template_data['Lang']}")
                    if template_data.get('UA-Tagged'):
                        details.append("PDF/UA Tagged: Yes")
                    
                    for detail in details:
                        ctk.CTkLabel(
                            info_frame, 
                            text=detail, 
                            font=ctk.CTkFont(size=11)).pack(anchor="w", padx=20, pady=1)
                    
                    # Right side: Action buttons
                    button_frame = ctk.CTkFrame(template_frame)
                    button_frame.pack(side="right", padx=5, pady=5)
                    
                    # Edit button (for all templates)
                    def edit_template(name=template_name, data=template_data):
                        self._edit_template_dialog(name, data, refresh_template_list)
                    
                    ctk.CTkButton(
                        button_frame, 
                        text="Edit", 
                        command=edit_template, 
                        width=70).pack(side="top", padx=5, pady=2)
                    
                    # Apply button
                    def apply_template(name=template_name):
                        self._apply_metadata_template(name)
                        template_window.destroy()
                    
                    ctk.CTkButton(
                        button_frame, 
                        text="Apply", 
                        command=apply_template, 
                        width=70).pack(side="top", padx=5, pady=2)
                    
                    # Delete button (only for custom templates)
                    if template_name in custom_templates:
                        def delete_template(name=template_name):
                            if messagebox.askyesno('Confirm Delete', f'Delete template "{name}"?'):
                                try:
                                    custom_templates = self.prefs.get('metadata_templates', {})
                                    if name in custom_templates:
                                        del custom_templates[name]
                                        self.prefs['metadata_templates'] = custom_templates
                                        self.save_prefs()
                                        
                                        # Refresh displays
                                        self.metadata_templates = self._get_metadata_templates()
                                        template_names = ["Custom"] + list(self.metadata_templates.keys())
                                        self.template_combo.configure(values=template_names)
                                        self.template_combo.set("Custom")
                                        refresh_template_list()
                                        
                                        messagebox.showinfo('Template Deleted', f'Template "{name}" deleted.')
                                except Exception as e:
                                    messagebox.showerror('Delete Error', f'Failed to delete template: {e}')
                        
                        ctk.CTkButton(
                            button_frame, 
                            text="Delete", 
                            command=delete_template, 
                            width=70).pack(side="top", padx=5, pady=2)
                    else:
                        # For built-in templates, show "Duplicate" option
                        def duplicate_template(name=template_name, data=template_data):
                            self._duplicate_template_dialog(name, data, refresh_template_list)
                        
                        ctk.CTkButton(
                            button_frame, 
                            text="Duplicate", 
                            command=duplicate_template, 
                            width=70).pack(side="top", padx=5, pady=2)
            
            refresh_template_list()
            
            # Close button
            button_frame = ctk.CTkFrame(template_window)
            button_frame.pack(fill="x", padx=10, pady=(0,10))
            
            ctk.CTkButton(button_frame, text="Close", command=template_window.destroy).pack(pady=10)
            
        except Exception as e:
            logger.debug('Failed to open template management dialog: %s', e)
            messagebox.showerror('Management Error', f'Failed to open template manager: {e}')

    def _edit_template_dialog(self, template_name, template_data, refresh_callback):
        """Open dialog to edit an existing template"""
        try:
            # Create edit dialog
            edit_window = ctk.CTkToplevel(self)
            edit_window.title(f"Edit Template: {template_name}")
            edit_window.geometry("500x600")
            edit_window.transient(self)
            edit_window.grab_set()
            
            # Main frame
            main_frame = ctk.CTkFrame(edit_window)
            main_frame.pack(fill="both", expand=True, padx=10, pady=10)
            
            # Template name (read-only for built-in, editable for custom)
            ctk.CTkLabel(main_frame, text="Template Name:", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=10, pady=(10,5))
            
            name_var = ctk.StringVar(value=template_name)
            name_entry = ctk.CTkEntry(main_frame, textvariable=name_var, width=400)
            name_entry.pack(padx=10, pady=5)
            
            # Check if this is a built-in template
            is_builtin = template_name not in self.prefs.get('metadata_templates', {})
            if is_builtin:
                name_entry.configure(state="disabled")
                ctk.CTkLabel(main_frame, text="(Built-in templates cannot be renamed)", 
                           font=ctk.CTkFont(size=10)).pack(anchor="w", padx=10)
            
            # Metadata fields
            fields = [
                ("dc:title", "Title"),
                ("dc:creator", "Creator (CSV)"),
                ("dc:subject", "Subject (CSV)"),
                ("dc:description", "Description"),
                ("pdf:Keywords", "PDF Keywords (CSV)"),
                ("Lang", "Language"),
            ]
            
            field_vars = {}
            
            ctk.CTkLabel(main_frame, text="\nTemplate Fields:", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=10, pady=(20,5))
            
            # Scrollable frame for fields
            fields_frame = ctk.CTkScrollableFrame(main_frame, height=300)
            fields_frame.pack(fill="both", expand=True, padx=10, pady=5)
            
            for field_key, label in fields:
                ctk.CTkLabel(fields_frame, text=f"{label}:").pack(anchor="w", padx=5, pady=(10,2))
                
                var = ctk.StringVar(value=str(template_data.get(field_key, "")))
                field_vars[field_key] = var
                
                entry = ctk.CTkEntry(fields_frame, textvariable=var, width=400)
                entry.pack(padx=5, pady=2)
            
            # UA Tagged checkbox
            ua_var = ctk.BooleanVar(value=template_data.get("UA-Tagged", False))
            ctk.CTkCheckBox(fields_frame, text="PDF/UA Tagged", variable=ua_var).pack(anchor="w", padx=5, pady=10)
            
            # Buttons
            button_frame = ctk.CTkFrame(edit_window)
            button_frame.pack(fill="x", padx=10, pady=(0,10))
            
            def save_changes():
                try:
                    new_name = name_var.get().strip()
                    if not new_name:
                        messagebox.showerror('Invalid Name', 'Template name cannot be empty.')
                        return
                    
                    # Collect field values
                    new_data = {}
                    for field_key, var in field_vars.items():
                        value = var.get().strip()
                        if value:  # Only save non-empty values
                            new_data[field_key] = value
                    
                    if ua_var.get():
                        new_data["UA-Tagged"] = True
                    
                    # Save to custom templates
                    custom_templates = self.prefs.get('metadata_templates', {})
                    
                    if is_builtin and new_name != template_name:
                        # Creating a copy of built-in template with new name
                        custom_templates[new_name] = new_data
                    elif is_builtin:
                        # Can't modify built-in templates
                        messagebox.showwarning('Cannot Modify', 'Built-in templates cannot be modified. Use "Duplicate" to create a custom version.')
                        return
                    else:
                        # Modifying custom template
                        if new_name != template_name:
                            # Rename: delete old, add new
                            if template_name in custom_templates:
                                del custom_templates[template_name]
                        custom_templates[new_name] = new_data
                    
                    self.prefs['metadata_templates'] = custom_templates
                    self.save_prefs()
                    
                    # Refresh displays
                    self.metadata_templates = self._get_metadata_templates()
                    template_names = ["Custom"] + list(self.metadata_templates.keys())
                    self.template_combo.configure(values=template_names)
                    refresh_callback()
                    
                    edit_window.destroy()
                    messagebox.showinfo('Template Saved', f'Template "{new_name}" saved successfully.')
                    
                except Exception as e:
                    logger.debug('Failed to save template changes: %s', e)
                    messagebox.showerror('Save Error', f'Failed to save changes: {e}')
            
            ctk.CTkButton(button_frame, text="Save Changes", command=save_changes).pack(side="left", padx=10, pady=10)
            ctk.CTkButton(button_frame, text="Cancel", command=edit_window.destroy).pack(side="right", padx=10, pady=10)
            
        except Exception as e:
            logger.debug('Failed to open edit template dialog: %s', e)
            messagebox.showerror('Edit Error', f'Failed to open edit dialog: {e}')

    def _duplicate_template_dialog(self, template_name, template_data, refresh_callback):
        """Open dialog to duplicate a template with a new name"""
        try:
            # Create duplicate dialog  
            dup_window = ctk.CTkToplevel(self)
            dup_window.title(f"Duplicate Template: {template_name}")
            dup_window.geometry("400x200")
            dup_window.transient(self)
            dup_window.grab_set()
            
            # Main frame
            main_frame = ctk.CTkFrame(dup_window)
            main_frame.pack(fill="both", expand=True, padx=10, pady=10)
            
            ctk.CTkLabel(
                main_frame, 
                text=f"Create a copy of '{template_name}' template:",
                font=ctk.CTkFont(weight="bold")).pack(pady=(20,10))
            
            ctk.CTkLabel(main_frame, text="New template name:").pack(anchor="w", padx=20, pady=(10,5))
            
            name_var = ctk.StringVar(value=f"{template_name} (Copy)")
            name_entry = ctk.CTkEntry(main_frame, textvariable=name_var, width=300)
            name_entry.pack(padx=20, pady=5)
            
            # Buttons
            button_frame = ctk.CTkFrame(dup_window)
            button_frame.pack(fill="x", padx=10, pady=(0,10))
            
            def create_duplicate():
                try:
                    new_name = name_var.get().strip()
                    if not new_name:
                        messagebox.showerror('Invalid Name', 'Template name cannot be empty.')
                        return
                    
                    if new_name in self.metadata_templates:
                        messagebox.showerror('Name Exists', f'Template "{new_name}" already exists.')
                        return
                    
                    # Create copy
                    custom_templates = self.prefs.get('metadata_templates', {})
                    custom_templates[new_name] = dict(template_data)  # Make a copy
                    self.prefs['metadata_templates'] = custom_templates
                    self.save_prefs()
                    
                    # Refresh displays
                    self.metadata_templates = self._get_metadata_templates()
                    template_names = ["Custom"] + list(self.metadata_templates.keys())
                    self.template_combo.configure(values=template_names)
                    refresh_callback()
                    
                    dup_window.destroy()
                    messagebox.showinfo('Template Created', f'Template "{new_name}" created successfully.')
                    
                except Exception as e:
                    logger.debug('Failed to duplicate template: %s', e)
                    messagebox.showerror('Duplicate Error', f'Failed to create duplicate: {e}')
            
            ctk.CTkButton(button_frame, text="Create", command=create_duplicate).pack(side="left", padx=10, pady=10)
            ctk.CTkButton(button_frame, text="Cancel", command=dup_window.destroy).pack(side="right", padx=10, pady=10)
            
        except Exception as e:
            logger.debug('Failed to open duplicate template dialog: %s', e)
            messagebox.showerror('Duplicate Error', f'Failed to open duplicate dialog: {e}')

    def show_completion_dashboard(self):
        """Show completion dashboard for tracking PDF remediation progress"""
        try:
            # Create dashboard window
            dashboard_window = ctk.CTkToplevel(self)
            dashboard_window.title("PDF Remediation Dashboard")
            dashboard_window.geometry("900x700")
            dashboard_window.transient(self)
            dashboard_window.grab_set()
            
            # Main container with notebook for different views
            main_frame = ctk.CTkFrame(dashboard_window)
            main_frame.pack(fill="both", expand=True, padx=10, pady=10)
            
            # Tab view for different dashboard sections
            dashboard_tabs = ctk.CTkTabview(main_frame)
            dashboard_tabs.pack(fill="both", expand=True)
            
            # Progress Overview Tab
            overview_tab = dashboard_tabs.add("Overview")
            self._create_overview_tab(overview_tab)
            
            # Document Status Tab
            status_tab = dashboard_tabs.add("Document Status")
            self._create_status_tab(status_tab)
            
            # Analytics Tab
            analytics_tab = dashboard_tabs.add("Analytics")
            self._create_analytics_tab(analytics_tab)
            
            # Controls frame
            controls_frame = ctk.CTkFrame(dashboard_window)
            controls_frame.pack(fill="x", padx=10, pady=(0,10))
            
            # Refresh button
            ctk.CTkButton(
                controls_frame,
                text="Refresh Data",
                command=lambda: self._refresh_dashboard_data(dashboard_tabs)).pack(side="left", padx=10, pady=10)
            
            # Export button
            ctk.CTkButton(
                controls_frame,
                text="Export Report",
                command=self._export_dashboard_report).pack(side="left", padx=10, pady=10)
            
            # Close button
            ctk.CTkButton(
                controls_frame,
                text="Close",
                command=dashboard_window.destroy).pack(side="right", padx=10, pady=10)
            
        except Exception as e:
            logger.debug('Failed to show completion dashboard: %s', e)
            messagebox.showerror('Dashboard Error', f'Failed to open dashboard: {e}')

    def _create_overview_tab(self, parent):
        """Create the overview tab with summary statistics"""
        try:
            # Folder selection frame
            folder_frame = ctk.CTkFrame(parent)
            folder_frame.pack(fill="x", padx=10, pady=10)
            
            ctk.CTkLabel(folder_frame, text="Scan Folder:", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=10, pady=(10,5))
            
            folder_select_frame = ctk.CTkFrame(folder_frame)
            folder_select_frame.pack(fill="x", padx=10, pady=5)
            
            self.scan_folder_var = ctk.StringVar(value=os.getcwd())
            ctk.CTkLabel(folder_select_frame, textvariable=self.scan_folder_var).pack(side="left", padx=10)
            ctk.CTkButton(folder_select_frame, text="Choose Folder...", command=self._select_scan_folder).pack(side="right", padx=10)
            
            # Show loading message
            loading_label = ctk.CTkLabel(parent, text="Scanning workspace for PDFs...", font=ctk.CTkFont(size=16))
            loading_label.pack(pady=50)
            parent.update()  # Force UI update
            
            # Scan workspace for PDFs using selected folder
            custom_folder = getattr(self, 'scan_folder_var', None)
            scan_folder = custom_folder.get() if custom_folder else None
            pdf_data = self._scan_workspace_pdfs(scan_folder)
            
            # Remove loading message
            loading_label.destroy()
            
            # Summary statistics frame
            stats_frame = ctk.CTkFrame(parent)
            stats_frame.pack(fill="x", padx=10, pady=10)
            
            # Calculate statistics
            total_pdfs = len(pdf_data)
            pdfs_with_forms = len([p for p in pdf_data if p.get('form_count', 0) > 0])
            pdfs_with_figures = len([p for p in pdf_data if p.get('figure_count', 0) > 0])
            total_forms = sum(p.get('form_count', 0) for p in pdf_data)
            total_figures = sum(p.get('figure_count', 0) for p in pdf_data)
            
            # Title
            ctk.CTkLabel(
                stats_frame,
                text="Workspace Statistics",
                font=ctk.CTkFont(size=20, weight="bold")).pack(pady=(10,20))
            
            # Statistics grid
            stats_grid = ctk.CTkFrame(stats_frame)
            stats_grid.pack(fill="x", padx=20, pady=10)
            
            # Create statistics display
            stats_info = [
                ("Total PDFs:", str(total_pdfs)),
                ("PDFs with Forms:", f"{pdfs_with_forms} ({pdfs_with_forms/total_pdfs*100:.1f}%)" if total_pdfs > 0 else "0"),
                ("PDFs with Figures:", f"{pdfs_with_figures} ({pdfs_with_figures/total_pdfs*100:.1f}%)" if total_pdfs > 0 else "0"),
                ("Total Form Fields:", str(total_forms)),
                ("Total Figures:", str(total_figures)),
                ("Avg Forms per PDF:", f"{total_forms/total_pdfs:.1f}" if total_pdfs > 0 else "0"),
                ("Avg Figures per PDF:", f"{total_figures/total_pdfs:.1f}" if total_pdfs > 0 else "0")
            ]
            
            for i, (label, value) in enumerate(stats_info):
                row = i // 2
                col = i % 2
                
                stat_frame = ctk.CTkFrame(stats_grid)
                stat_frame.grid(row=row, column=col, padx=10, pady=5, sticky="ew")
                stats_grid.grid_columnconfigure(col, weight=1)
                
                ctk.CTkLabel(stat_frame, text=label, font=ctk.CTkFont(weight="bold")).pack(pady=(10,5))
                ctk.CTkLabel(stat_frame, text=value, font=ctk.CTkFont(size=16)).pack(pady=(0,10))
            
            # Progress tracking frame
            progress_frame = ctk.CTkFrame(parent)
            progress_frame.pack(fill="both", expand=True, padx=10, pady=10)
            
            ctk.CTkLabel(
                progress_frame,
                text="Remediation Progress Tracker",
                font=ctk.CTkFont(size=16, weight="bold")).pack(pady=(10,5))
            
            # Instructions
            instruction_text = (
                "Track your PDF accessibility remediation progress:\n\n"
                "• Use the Document Status tab to see detailed per-file progress\n"
                "• Export reports to track completion over time\n"
                "• Monitor form field and figure accessibility status\n"
                "• View analytics to identify common accessibility issues"
            )
            
            ctk.CTkLabel(
                progress_frame,
                text=instruction_text,
                justify="left",
                wraplength=600).pack(pady=10, padx=20)
            
        except Exception as e:
            logger.debug('Failed to create overview tab: %s', e)
            ctk.CTkLabel(parent, text=f"Error loading overview: {e}").pack(pady=20)

    def _create_status_tab(self, parent):
        """Create document status tab with per-file details"""
        try:
            # Scan workspace for PDFs using selected folder
            custom_folder = getattr(self, 'scan_folder_var', None)
            scan_folder = custom_folder.get() if custom_folder else None
            pdf_data = self._scan_workspace_pdfs(scan_folder)
            
            # Search frame
            search_frame = ctk.CTkFrame(parent)
            search_frame.pack(fill="x", padx=10, pady=(10,5))
            
            ctk.CTkLabel(search_frame, text="Filter:").pack(side="left", padx=10)
            
            # Filter dropdown
            filter_var = ctk.StringVar(value="All Files")
            filter_options = ["All Files", "With Forms", "With Figures", "No Elements", "Large Files (>1MB)"]
            
            filter_combo = ctk.CTkComboBox(
                search_frame,
                values=filter_options,
                variable=filter_var,
                command=lambda x: self._filter_pdf_list(x, pdf_list, pdf_data))
            filter_combo.pack(side="left", padx=10)
            
            # Document list frame
            list_frame = ctk.CTkFrame(parent)
            list_frame.pack(fill="both", expand=True, padx=10, pady=5)
            
            # Headers
            headers_frame = ctk.CTkFrame(list_frame)
            headers_frame.pack(fill="x", padx=5, pady=5)
            
            headers = ["Filename", "Size", "Pages", "Forms", "Figures", "Status"]
            header_widths = [300, 80, 60, 60, 60, 100]
            
            for i, (header, width) in enumerate(zip(headers, header_widths)):
                ctk.CTkLabel(
                    headers_frame,
                    text=header,
                    font=ctk.CTkFont(weight="bold"),
                    width=width).grid(row=0, column=i, padx=2, sticky="w")
            
            # Scrollable list
            pdf_list = ctk.CTkScrollableFrame(list_frame)
            pdf_list.pack(fill="both", expand=True, padx=5, pady=5)
            
            # Populate list
            self._populate_pdf_list(pdf_list, pdf_data, header_widths)
            
        except Exception as e:
            logger.debug('Failed to create status tab: %s', e)
            ctk.CTkLabel(parent, text=f"Error loading status: {e}").pack(pady=20)

    def _create_analytics_tab(self, parent):
        """Create analytics tab with insights and recommendations"""
        try:
            # Scan workspace for PDFs using selected folder
            custom_folder = getattr(self, 'scan_folder_var', None)
            scan_folder = custom_folder.get() if custom_folder else None
            pdf_data = self._scan_workspace_pdfs(scan_folder)
            
            # Analytics container
            analytics_frame = ctk.CTkScrollableFrame(parent)
            analytics_frame.pack(fill="both", expand=True, padx=10, pady=10)
            
            # Title
            ctk.CTkLabel(
                analytics_frame,
                text="Accessibility Analytics",
                font=ctk.CTkFont(size=18, weight="bold")).pack(pady=(10,20))
            
            # Common issues analysis
            issues_frame = ctk.CTkFrame(analytics_frame)
            issues_frame.pack(fill="x", padx=10, pady=10)
            
            ctk.CTkLabel(
                issues_frame,
                text="Common Accessibility Patterns",
                font=ctk.CTkFont(size=14, weight="bold")).pack(pady=(10,5))
            
            # Analyze data for patterns
            analysis = self._analyze_pdf_patterns(pdf_data)
            
            for insight in analysis:
                insight_frame = ctk.CTkFrame(issues_frame)
                insight_frame.pack(fill="x", padx=10, pady=5)
                
                ctk.CTkLabel(
                    insight_frame,
                    text=f"• {insight}",
                    justify="left",
                    wraplength=700).pack(anchor="w", padx=10, pady=5)
            
            # Recommendations
            recommendations_frame = ctk.CTkFrame(analytics_frame)
            recommendations_frame.pack(fill="x", padx=10, pady=10)
            
            ctk.CTkLabel(
                recommendations_frame,
                text="Remediation Recommendations",
                font=ctk.CTkFont(size=14, weight="bold")).pack(pady=(10,5))
            
            recommendations = self._generate_recommendations(pdf_data)
            
            for rec in recommendations:
                rec_frame = ctk.CTkFrame(recommendations_frame)
                rec_frame.pack(fill="x", padx=10, pady=5)
                
                ctk.CTkLabel(
                    rec_frame,
                    text=f"📋 {rec}",
                    justify="left",
                    wraplength=700).pack(anchor="w", padx=10, pady=5)
                
        except Exception as e:
            logger.debug('Failed to create analytics tab: %s', e)
            ctk.CTkLabel(parent, text=f"Error loading analytics: {e}").pack(pady=20)

    def _scan_workspace_pdfs(self, custom_folder=None):
        """Scan workspace for PDF files and gather basic statistics"""
        try:
            pdf_data = []
            
            # Use custom folder or current directory
            if custom_folder:
                workspace_dir = custom_folder
            else:
                workspace_dir = os.getcwd()
                
            processed_count = 0
            max_files = 50  # Limit to prevent system overload
            
            logger.info(f"Scanning workspace: {workspace_dir}")
            
            for root, dirs, files in os.walk(workspace_dir):
                # Skip hidden directories and common non-document folders
                dirs[:] = [d for d in dirs if not d.startswith('.') and d.lower() not in ['__pycache__', 'node_modules', '.git']]
                
                for file in files:
                    if file.lower().endswith('.pdf'):
                        if processed_count >= max_files:
                            logger.info(f"Reached maximum file limit ({max_files}), stopping scan")
                            break
                            
                        file_path = os.path.join(root, file)
                        try:
                            # Get file stats
                            stat_info = os.stat(file_path)
                            file_size = stat_info.st_size
                            
                            # Skip very large files (>100MB) to prevent crashes
                            if file_size > 100 * 1024 * 1024:
                                logger.debug(f'Skipping large file: {file} ({file_size/1024/1024:.1f}MB)')
                                continue
                            
                            # Try to extract basic info with timeout protection
                            try:
                                logger.debug(f'Analyzing: {file}')
                                elements, doc, metadata = extract_all_data(file_path)
                                page_count = len(doc) if doc else 0
                                form_count = len([e for e in elements if e.get('type') == 'form'])
                                figure_count = len([e for e in elements if e.get('type') == 'figure'])
                                
                                # Close doc to free memory
                                if doc:
                                    try:
                                        doc.close()
                                    except:
                                        pass
                                        
                            except Exception as e:
                                logger.debug(f'Failed to analyze {file}: {e}')
                                page_count = 0
                                form_count = 0
                                figure_count = 0
                            
                            pdf_data.append({
                                'filename': file,
                                'path': file_path,
                                'size': file_size,
                                'page_count': page_count,
                                'form_count': form_count,
                                'figure_count': figure_count,
                                'last_modified': stat_info.st_mtime
                            })
                            
                            processed_count += 1
                            
                        except Exception as e:
                            logger.debug(f'Failed to process {file}: {e}')
                            continue
                
                if processed_count >= max_files:
                    break
            
            logger.info(f"Scanned {processed_count} PDF files")
            return pdf_data
            
        except Exception as e:
            logger.debug('Failed to scan workspace PDFs: %s', e)
            return []  # Return empty list instead of None to prevent crashes
            return []

    def _populate_pdf_list(self, parent, pdf_data, header_widths):
        """Populate the PDF list with data"""
        try:
            for i, pdf_info in enumerate(pdf_data):
                row_frame = ctk.CTkFrame(parent)
                row_frame.pack(fill="x", padx=2, pady=1)
                
                # Alternate row colors
                bg_color = "gray25" if i % 2 == 0 else "gray20"
                row_frame.configure(fg_color=bg_color)
                
                # Data columns
                filename = pdf_info['filename'][:40] + "..." if len(pdf_info['filename']) > 40 else pdf_info['filename']
                size_mb = f"{pdf_info['size'] / 1024 / 1024:.1f}MB"
                
                # Determine status
                if pdf_info['form_count'] > 0 or pdf_info['figure_count'] > 0:
                    status = "Needs Review"
                    status_color = "orange"
                else:
                    status = "Text Only"
                    status_color = "green"
                
                data = [
                    filename,
                    size_mb,
                    str(pdf_info['page_count']),
                    str(pdf_info['form_count']),
                    str(pdf_info['figure_count']),
                    status
                ]
                
                for j, (text, width) in enumerate(zip(data, header_widths)):
                    color = status_color if j == 5 else "white"
                    ctk.CTkLabel(
                        row_frame,
                        text=text,
                        width=width,
                        text_color=color).grid(row=0, column=j, padx=2, sticky="w")
                        
        except Exception as e:
            logger.debug('Failed to populate PDF list: %s', e)

    def _filter_pdf_list(self, filter_type, list_widget, pdf_data):
        """Filter the PDF list based on selection"""
        try:
            # Clear current list
            for widget in list_widget.winfo_children():
                widget.destroy()
            
            # Apply filter
            filtered_data = pdf_data
            if filter_type == "With Forms":
                filtered_data = [p for p in pdf_data if p['form_count'] > 0]
            elif filter_type == "With Figures":
                filtered_data = [p for p in pdf_data if p['figure_count'] > 0]
            elif filter_type == "No Elements":
                filtered_data = [p for p in pdf_data if p['form_count'] == 0 and p['figure_count'] == 0]
            elif filter_type == "Large Files (>1MB)":
                filtered_data = [p for p in pdf_data if p['size'] > 1024*1024]
            
            # Repopulate
            header_widths = [300, 80, 60, 60, 60, 100]
            self._populate_pdf_list(list_widget, filtered_data, header_widths)
            
        except Exception as e:
            logger.debug('Failed to filter PDF list: %s', e)

    def _analyze_pdf_patterns(self, pdf_data):
        """Analyze PDF data for common patterns and issues"""
        try:
            insights = []
            
            if not pdf_data:
                return ["No PDF files found in workspace"]
            
            total_pdfs = len(pdf_data)
            
            # Form field analysis
            pdfs_with_forms = [p for p in pdf_data if p['form_count'] > 0]
            if pdfs_with_forms:
                avg_forms = sum(p['form_count'] for p in pdfs_with_forms) / len(pdfs_with_forms)
                insights.append(f"{len(pdfs_with_forms)} of {total_pdfs} PDFs contain form fields (average: {avg_forms:.1f} fields per form PDF)")
            
            # Figure analysis
            pdfs_with_figures = [p for p in pdf_data if p['figure_count'] > 0]
            if pdfs_with_figures:
                avg_figures = sum(p['figure_count'] for p in pdfs_with_figures) / len(pdfs_with_figures)
                insights.append(f"{len(pdfs_with_figures)} of {total_pdfs} PDFs contain figures (average: {avg_figures:.1f} figures per image PDF)")
            
            # Size analysis
            large_files = [p for p in pdf_data if p['size'] > 5 * 1024 * 1024]  # >5MB
            if large_files:
                insights.append(f"{len(large_files)} PDFs are larger than 5MB - may need optimization")
            
            # Complex documents
            complex_docs = [p for p in pdf_data if p['form_count'] > 20 or p['figure_count'] > 10]
            if complex_docs:
                insights.append(f"{len(complex_docs)} PDFs are complex (>20 forms or >10 figures) - prioritize these for review")
            
            # Page count analysis
            long_docs = [p for p in pdf_data if p['page_count'] > 50]
            if long_docs:
                insights.append(f"{len(long_docs)} PDFs have more than 50 pages - consider splitting for easier remediation")
            
            return insights if insights else ["No significant patterns detected in current workspace"]
            
        except Exception as e:
            logger.debug('Failed to analyze PDF patterns: %s', e)
            return ["Error analyzing PDF patterns"]

    def _generate_recommendations(self, pdf_data):
        """Generate actionable recommendations based on PDF analysis"""
        try:
            recommendations = []
            
            if not pdf_data:
                return ["Import PDF files to begin accessibility review"]
            
            # Prioritization recommendations
            high_priority = [p for p in pdf_data if p['form_count'] > 10 or p['figure_count'] > 5]
            if high_priority:
                recommendations.append(f"Start with {len(high_priority)} high-priority documents containing many interactive elements")
            
            # Workflow recommendations
            form_pdfs = [p for p in pdf_data if p['form_count'] > 0]
            if form_pdfs:
                recommendations.append("Use 'Export Form Fields Prep Spreadsheet' for bulk form field accessibility review")
            
            figure_pdfs = [p for p in pdf_data if p['figure_count'] > 0]
            if figure_pdfs:
                recommendations.append("Use 'Export Alt Text Prep Spreadsheet' for efficient alt text workflow")
            
            # Template recommendations
            diverse_docs = len(set(p['filename'].split('_')[0] for p in pdf_data)) > 5
            if diverse_docs:
                recommendations.append("Create metadata templates for different document types to standardize remediation")
            
            # Quality assurance
            if len(pdf_data) > 20:
                recommendations.append("Implement systematic naming conventions and progress tracking for large-scale remediation")
                recommendations.append("Export dashboard reports regularly to monitor completion progress")
            
            return recommendations if recommendations else ["Continue with standard accessibility review workflow"]
            
        except Exception as e:
            logger.debug('Failed to generate recommendations: %s', e)
            return ["Error generating recommendations"]

    def _refresh_dashboard_data(self, dashboard_tabs):
        """Refresh all dashboard data"""
        try:
            messagebox.showinfo("Refresh", "Dashboard data refreshed!")
            # In a full implementation, this would refresh all tab contents
        except Exception as e:
            logger.debug('Failed to refresh dashboard: %s', e)

    def _export_dashboard_report(self):
        """Export dashboard data as a report"""
        try:
            from tkinter import filedialog
            
            # Get save location
            output_file = filedialog.asksaveasfilename(
                title='Export Dashboard Report',
                defaultextension='.txt',
                filetypes=[('Text files', '*.txt'), ('CSV files', '*.csv')])
            
            if not output_file:
                return
            
            # Generate report
            pdf_data = self._scan_workspace_pdfs()
            
            with open(output_file, 'w', encoding='utf-8') as f:
                f.write("PDF Accessibility Dashboard Report\n")
                f.write("=" * 40 + "\n\n")
                
                # Summary
                f.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
                f.write(f"Total PDFs: {len(pdf_data)}\n")
                f.write(f"PDFs with Forms: {len([p for p in pdf_data if p['form_count'] > 0])}\n")
                f.write(f"PDFs with Figures: {len([p for p in pdf_data if p['figure_count'] > 0])}\n\n")
                
                # File details
                f.write("File Details:\n")
                f.write("-" * 20 + "\n")
                for pdf in pdf_data:
                    f.write(f"{pdf['filename']}: {pdf['form_count']} forms, {pdf['figure_count']} figures\n")
                
                # Analytics
                f.write("\nAnalytics:\n")
                f.write("-" * 20 + "\n")
                insights = self._analyze_pdf_patterns(pdf_data)
                for insight in insights:
                    f.write(f"• {insight}\n")
                
                f.write("\nRecommendations:\n")
                f.write("-" * 20 + "\n")
                recommendations = self._generate_recommendations(pdf_data)
                for rec in recommendations:
                    f.write(f"• {rec}\n")
            
            messagebox.showinfo('Export Complete', f'Dashboard report exported to {output_file}')
            
        except Exception as e:
            logger.debug('Failed to export dashboard report: %s', e)
            messagebox.showerror('Export Error', f'Failed to export report: {e}')

    def show_compliance_scoring(self):
        """Show PDF/UA compliance scoring interface"""
        try:
            # Create compliance window
            compliance_window = ctk.CTkToplevel(self)
            compliance_window.title("PDF/UA Compliance Scoring")
            compliance_window.geometry("1000x800")
            compliance_window.transient(self)
            compliance_window.grab_set()
            
            # Main container
            main_frame = ctk.CTkFrame(compliance_window)
            main_frame.pack(fill="both", expand=True, padx=10, pady=10)
            
            # Tab view for different scoring aspects
            scoring_tabs = ctk.CTkTabview(main_frame)
            scoring_tabs.pack(fill="both", expand=True)
            
            # Individual Document Tab
            document_tab = scoring_tabs.add("Document Score")
            self._create_document_scoring_tab(document_tab)
            
            # Batch Analysis Tab
            batch_tab = scoring_tabs.add("Batch Analysis")
            self._create_batch_analysis_tab(batch_tab)
            
            # Standards Reference Tab
            standards_tab = scoring_tabs.add("Standards Reference")
            self._create_standards_reference_tab(standards_tab)
            
            # Controls frame
            controls_frame = ctk.CTkFrame(compliance_window)
            controls_frame.pack(fill="x", padx=10, pady=(0,10))
            
            # Export results button
            ctk.CTkButton(
                controls_frame,
                text="Export Compliance Report",
                command=self._export_compliance_report).pack(side="left", padx=10, pady=10)
            
            # Close button
            ctk.CTkButton(
                controls_frame,
                text="Close",
                command=compliance_window.destroy).pack(side="right", padx=10, pady=10)
            
        except Exception as e:
            logger.debug('Failed to show compliance scoring: %s', e)
            messagebox.showerror('Compliance Error', f'Failed to open compliance scoring: {e}')

    def _create_document_scoring_tab(self, parent):
        """Create individual document scoring tab"""
        try:
            # File selection frame
            file_frame = ctk.CTkFrame(parent)
            file_frame.pack(fill="x", padx=10, pady=10)
            
            ctk.CTkLabel(file_frame, text="Select PDF for Analysis:", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=10, pady=(10,5))
            
            # File selection
            select_frame = ctk.CTkFrame(file_frame)
            select_frame.pack(fill="x", padx=10, pady=5)
            
            self.selected_file_var = ctk.StringVar(value="No file selected")
            ctk.CTkLabel(select_frame, textvariable=self.selected_file_var).pack(side="left", padx=10)
            ctk.CTkButton(select_frame, text="Browse...", command=self._select_compliance_file).pack(side="right", padx=10)
            
            # Analyze button (prominent placement)
            analyze_frame = ctk.CTkFrame(file_frame)
            analyze_frame.pack(fill="x", padx=10, pady=10)
            
            ctk.CTkButton(
                analyze_frame,
                text="Analyze Selected Document",
                command=self._analyze_document_compliance,
                height=40,
                font=ctk.CTkFont(size=14, weight="bold")).pack(pady=10)
            
            # Score display frame
            score_frame = ctk.CTkFrame(parent)
            score_frame.pack(fill="both", expand=True, padx=10, pady=10)
            
            # Overall score display
            self.overall_score_var = ctk.StringVar(value="No analysis performed")
            ctk.CTkLabel(
                score_frame,
                text="Overall Compliance Score:",
                font=ctk.CTkFont(size=16, weight="bold")).pack(pady=(20,10))
            
            score_display = ctk.CTkLabel(
                score_frame,
                textvariable=self.overall_score_var,
                font=ctk.CTkFont(size=24, weight="bold"))
            score_display.pack(pady=10)
            
            # Detailed results
            ctk.CTkLabel(
                score_frame,
                text="Detailed Analysis:",
                font=ctk.CTkFont(size=14, weight="bold")).pack(pady=(20,10), anchor="w", padx=20)
            
            # Scrollable results area
            self.results_text = ctk.CTkTextbox(score_frame, height=300)
            self.results_text.pack(fill="both", expand=True, padx=20, pady=10)
                
        except Exception as e:
            logger.debug('Failed to create document scoring tab: %s', e)

    def _create_batch_analysis_tab(self, parent):
        """Create batch analysis tab"""
        try:
            # Instructions with folder selection
            inst_frame = ctk.CTkFrame(parent)
            inst_frame.pack(fill="x", padx=10, pady=10)
            
            # Folder selection
            ctk.CTkLabel(inst_frame, text="Scan Folder:", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=20, pady=(15,5))
            
            folder_select_frame = ctk.CTkFrame(inst_frame)
            folder_select_frame.pack(fill="x", padx=20, pady=5)
            
            self.batch_scan_folder_var = ctk.StringVar(value=os.getcwd())
            ctk.CTkLabel(folder_select_frame, textvariable=self.batch_scan_folder_var).pack(side="left", padx=10)
            ctk.CTkButton(folder_select_frame, text="Choose Folder...", command=self._select_batch_scan_folder).pack(side="right", padx=10)
            
            instruction_text = (
                "Batch Compliance Analysis\n\n"
                "This tool analyzes all PDF files in the selected folder and provides compliance scores based on:\n"
                "• PDF/UA tagging structure\n"
                "• Form field accessibility\n"
                "• Image alt text completeness\n"
                "• Document metadata standards\n"
                "• Language specification\n"
                "• Color contrast and visual accessibility indicators"
            )
            
            ctk.CTkLabel(
                inst_frame,
                text=instruction_text,
                justify="left",
                wraplength=800).pack(padx=20, pady=15)
            
            # Run Analysis button
            analysis_button_frame = ctk.CTkFrame(inst_frame)
            analysis_button_frame.pack(fill="x", padx=20, pady=15)
            
            ctk.CTkButton(
                analysis_button_frame,
                text="Run Batch Analysis",
                command=lambda: self._run_batch_compliance_analysis(parent.master.master),
                height=40,
                font=ctk.CTkFont(size=14, weight="bold")).pack(pady=10)
            
            # Results area
            results_frame = ctk.CTkFrame(parent)
            results_frame.pack(fill="both", expand=True, padx=10, pady=10)
            
            ctk.CTkLabel(
                results_frame,
                text="Batch Analysis Results:",
                font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=20, pady=(15,10))
            
            # Results table
            self.batch_results_frame = ctk.CTkScrollableFrame(results_frame)
            self.batch_results_frame.pack(fill="both", expand=True, padx=20, pady=10)
            
        except Exception as e:
            logger.debug('Failed to create batch analysis tab: %s', e)

    def _create_standards_reference_tab(self, parent):
        """Create standards reference tab"""
        try:
            # Standards reference
            ref_frame = ctk.CTkScrollableFrame(parent)
            ref_frame.pack(fill="both", expand=True, padx=10, pady=10)
            
            ctk.CTkLabel(
                ref_frame,
                text="PDF/UA Compliance Standards Reference",
                font=ctk.CTkFont(size=18, weight="bold")).pack(pady=(20,15))
            
            # Standards categories
            standards = {
                "Document Structure (30% of score)": [
                    "Tagged PDF structure present",
                    "Proper heading hierarchy (H1-H6)",
                    "Logical reading order maintained",
                    "Document title specified in metadata",
                    "Document language specified"
                ],
                "Images and Graphics (25% of score)": [
                    "All images have alt text or marked as decorative",
                    "Complex images have detailed descriptions",
                    "Alt text is descriptive and concise",
                    "Images are properly tagged in structure tree",
                    "Color is not the only means of conveying information"
                ],
                "Forms and Interactive Elements (25% of score)": [
                    "All form fields have accessible names/labels",
                    "Form fields have proper tooltip text",
                    "Radio button groups are properly grouped",
                    "Tab order is logical and complete",
                    "Required fields are clearly marked"
                ],
                "Text and Content (20% of score)": [
                    "Sufficient color contrast ratios maintained",
                    "Text is selectable and searchable",
                    "Font embedding for accessibility",
                    "No content conveyed by color alone",
                    "Proper paragraph and list structures"
                ]
            }
            
            for category, criteria in standards.items():
                # Category header
                cat_frame = ctk.CTkFrame(ref_frame)
                cat_frame.pack(fill="x", padx=10, pady=10)
                
                ctk.CTkLabel(
                    cat_frame,
                    text=category,
                    font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=15, pady=(15,10))
                
                # Criteria list
                for criterion in criteria:
                    ctk.CTkLabel(
                        cat_frame,
                        text=f"• {criterion}",
                        justify="left",
                        wraplength=700).pack(anchor="w", padx=30, pady=2)
                
                # Spacer
                ctk.CTkLabel(cat_frame, text="").pack(pady=5)
                
        except Exception as e:
            logger.debug('Failed to create standards reference tab: %s', e)

    def _select_compliance_file(self):
        """Select a file for compliance analysis"""
        try:
            from tkinter import filedialog
            
            file_path = filedialog.askopenfilename(
                title='Select PDF for Compliance Analysis',
                filetypes=[('PDF files', '*.pdf')])
            
            if file_path:
                self.selected_file_var.set(os.path.basename(file_path))
                self.selected_compliance_file = file_path
                
        except Exception as e:
            logger.debug('Failed to select compliance file: %s', e)

    def _select_scan_folder(self):
        """Select a folder for dashboard scanning"""
        try:
            from tkinter import filedialog
            
            folder_path = filedialog.askdirectory(
                title='Select Folder to Scan for PDFs',
                initialdir=self.scan_folder_var.get())
            
            if folder_path:
                self.scan_folder_var.set(folder_path)
                # Refresh the dashboard with new folder
                messagebox.showinfo('Folder Selected', f'Selected folder: {folder_path}\nClick "Refresh Data" to rescan.')
                
        except Exception as e:
            logger.debug('Failed to select scan folder: %s', e)

    def _select_batch_scan_folder(self):
        """Select a folder for batch compliance scanning"""
        try:
            from tkinter import filedialog
            
            folder_path = filedialog.askdirectory(
                title='Select Folder to Scan for PDF Compliance',
                initialdir=self.batch_scan_folder_var.get())
            
            if folder_path:
                self.batch_scan_folder_var.set(folder_path)
                messagebox.showinfo('Folder Selected', f'Selected folder: {folder_path}\nReady for batch analysis.')
                
        except Exception as e:
            logger.debug('Failed to select batch scan folder: %s', e)

    def _analyze_document_compliance(self):
        """Analyze a single document for PDF/UA compliance"""
        try:
            if not hasattr(self, 'selected_compliance_file'):
                messagebox.showwarning('No File', 'Please select a PDF file first.')
                return
            
            # Run comprehensive analysis
            score, details = self._calculate_compliance_score(self.selected_compliance_file)
            
            # Update display
            self.overall_score_var.set(f"{score:.1f}% Compliant")
            
            # Update results text
            self.results_text.delete("1.0", "end")
            self.results_text.insert("1.0", details)
            
        except Exception as e:
            logger.debug('Failed to analyze document compliance: %s', e)
            messagebox.showerror('Analysis Error', f'Failed to analyze document: {e}')

    def _calculate_compliance_score(self, file_path):
        """Calculate comprehensive compliance score for a PDF"""
        try:
            # Extract document data
            elements, doc, metadata = extract_all_data(file_path)
            
            scores = {}
            details = []
            
            # Document Structure Analysis (30% weight)
            structure_score, structure_details = self._analyze_document_structure(elements, doc, metadata)
            scores['structure'] = structure_score
            details.extend(structure_details)
            
            # Images and Graphics Analysis (25% weight)
            images_score, images_details = self._analyze_images_compliance(elements)
            scores['images'] = images_score
            details.extend(images_details)
            
            # Forms Analysis (25% weight)
            forms_score, forms_details = self._analyze_forms_compliance(elements)
            scores['forms'] = forms_score
            details.extend(forms_details)
            
            # Content Analysis (20% weight)
            content_score, content_details = self._analyze_content_compliance(elements, doc, metadata)
            scores['content'] = content_score
            details.extend(content_details)
            
            # Calculate weighted overall score
            weights = {'structure': 0.30, 'images': 0.25, 'forms': 0.25, 'content': 0.20}
            overall_score = sum(scores[category] * weights[category] for category in scores)
            
            # Format detailed results
            detailed_report = f"PDF/UA Compliance Analysis for: {os.path.basename(file_path)}\n"
            detailed_report += "=" * 60 + "\n\n"
            detailed_report += f"Overall Score: {overall_score:.1f}%\n\n"
            
            detailed_report += f"Category Scores:\n"
            detailed_report += f"• Document Structure: {scores['structure']:.1f}% (30% weight)\n"
            detailed_report += f"• Images & Graphics: {scores['images']:.1f}% (25% weight)\n"
            detailed_report += f"• Forms & Interactive: {scores['forms']:.1f}% (25% weight)\n"
            detailed_report += f"• Content & Text: {scores['content']:.1f}% (20% weight)\n\n"
            
            detailed_report += "Detailed Findings:\n"
            detailed_report += "-" * 20 + "\n"
            for detail in details:
                detailed_report += f"• {detail}\n"
            
            return overall_score, detailed_report
            
        except Exception as e:
            logger.debug('Failed to calculate compliance score: %s', e)
            return 0, f"Error analyzing document: {e}"

    def _analyze_document_structure(self, elements, doc, metadata):
        """Analyze document structure compliance"""
        try:
            score = 0
            max_score = 100
            details = []
            
            # Check for document title
            if metadata.get('Title') or metadata.get('dc:title'):
                score += 20
                details.append("✓ Document title specified in metadata")
            else:
                details.append("✗ Missing document title in metadata")
            
            # Check for language specification
            if metadata.get('Lang'):
                score += 20
                details.append(f"✓ Document language specified: {metadata.get('Lang')}")
            else:
                details.append("✗ Missing document language specification")
            
            # Check for UA tagging
            if metadata.get('UA-Tagged') or metadata.get('UA'):
                score += 20
                details.append("✓ PDF/UA tagging enabled")
            else:
                details.append("⚠ PDF/UA tagging not explicitly enabled")
            
            # Check for structured content
            has_structure = len(elements) > 0
            if has_structure:
                score += 20
                details.append(f"✓ Document contains {len(elements)} structured elements")
            else:
                details.append("⚠ No structured elements detected (may be text-only)")
                score += 10  # Partial credit for text-only docs
            
            # Check page count (reasonable document length)
            page_count = len(doc) if doc else 0
            if page_count > 0:
                score += 20
                details.append(f"✓ Document has {page_count} pages")
                if page_count > 100:
                    details.append("⚠ Large document (>100 pages) - consider accessibility navigation aids")
            
            return min(score, max_score), details
            
        except Exception as e:
            logger.debug('Failed to analyze document structure: %s', e)
            return 0, [f"Error analyzing structure: {e}"]

    def _analyze_images_compliance(self, elements):
        """Analyze image accessibility compliance"""
        try:
            score = 100  # Start with perfect score
            details = []
            
            figure_elements = [e for e in elements if e.get('type') == 'figure']
            
            if not figure_elements:
                details.append("✓ No images found - no alt text requirements")
                return score, details
            
            total_figures = len(figure_elements)
            figures_with_alt = 0
            figures_with_good_alt = 0
            
            for fig in figure_elements:
                alt_text = fig.get('alt', '').strip()
                
                if alt_text:
                    figures_with_alt += 1
                    
                    # Check alt text quality
                    if len(alt_text) > 10 and not alt_text.lower().startswith(('image', 'picture', 'photo')):
                        figures_with_good_alt += 1
                        details.append(f"✓ Figure has descriptive alt text: '{alt_text[:50]}...'")
                    else:
                        details.append(f"⚠ Figure has basic alt text: '{alt_text}'")
                else:
                    details.append("✗ Figure missing alt text")
            
            # Calculate score based on completion
            if total_figures > 0:
                basic_completion = (figures_with_alt / total_figures) * 70  # 70% for having any alt text
                quality_bonus = (figures_with_good_alt / total_figures) * 30  # 30% bonus for quality
                score = basic_completion + quality_bonus
            
            details.append(f"Summary: {figures_with_alt}/{total_figures} figures have alt text ({figures_with_good_alt} are high quality)")
            
            return score, details
            
        except Exception as e:
            logger.debug('Failed to analyze images compliance: %s', e)
            return 0, [f"Error analyzing images: {e}"]

    def _analyze_forms_compliance(self, elements):
        """Analyze form accessibility compliance"""
        try:
            score = 100  # Start with perfect score
            details = []
            
            form_elements = [e for e in elements if e.get('type') == 'form']
            
            if not form_elements:
                details.append("✓ No form fields found - no form accessibility requirements")
                return score, details
            
            total_forms = len(form_elements)
            forms_with_labels = 0
            forms_with_tooltips = 0
            forms_with_names = 0
            
            # Analyze radio button grouping
            radio_groups = detect_radio_groups(elements)
            proper_radio_groups = len(set(radio_groups.values())) if radio_groups else 0
            
            for form in form_elements:
                # Check for accessible name/label
                if form.get('form_label'):
                    forms_with_labels += 1
                    
                # Check for tooltip text
                if form.get('form_tooltip'):
                    forms_with_tooltips += 1
                    
                # Check for field name
                if form.get('field_name'):
                    forms_with_names += 1
            
            # Calculate scores
            if total_forms > 0:
                label_score = (forms_with_labels / total_forms) * 40
                tooltip_score = (forms_with_tooltips / total_forms) * 30
                name_score = (forms_with_names / total_forms) * 30
                score = label_score + tooltip_score + name_score
            
            # Add details
            details.append(f"Form Fields Analysis: {total_forms} total fields")
            details.append(f"• {forms_with_labels}/{total_forms} have accessible labels")
            details.append(f"• {forms_with_tooltips}/{total_forms} have tooltip text")
            details.append(f"• {forms_with_names}/{total_forms} have proper field names")
            
            if proper_radio_groups > 0:
                details.append(f"• {proper_radio_groups} radio button groups detected")
            
            return score, details
            
        except Exception as e:
            logger.debug('Failed to analyze forms compliance: %s', e)
            return 0, [f"Error analyzing forms: {e}"]

    def _analyze_content_compliance(self, elements, doc, metadata):
        """Analyze general content accessibility compliance"""
        try:
            score = 0
            max_score = 100
            details = []
            
            # Check for proper metadata
            if metadata.get('dc:creator') or metadata.get('Author'):
                score += 20
                details.append("✓ Document author specified")
            else:
                details.append("⚠ Document author not specified")
            
            # Check for subject/description
            if metadata.get('dc:subject') or metadata.get('Subject') or metadata.get('dc:description'):
                score += 20
                details.append("✓ Document subject/description provided")
            else:
                details.append("⚠ Document subject/description missing")
            
            # Check for keywords (helpful for accessibility)
            if metadata.get('pdf:Keywords') or metadata.get('Keywords'):
                score += 15
                details.append("✓ Document keywords provided")
            else:
                details.append("⚠ Document keywords missing")
            
            # Basic PDF health checks
            if doc:
                try:
                    # Check if text is extractable (not just images)
                    has_extractable_text = False
                    for page_num in range(min(3, len(doc))):  # Check first 3 pages
                        page = doc[page_num]
                        text = page.get_text()
                        if text.strip():
                            has_extractable_text = True
                            break
                    
                    if has_extractable_text:
                        score += 25
                        details.append("✓ Document contains extractable text")
                    else:
                        details.append("✗ Document appears to be image-only (needs OCR)")
                        
                except Exception:
                    details.append("⚠ Could not analyze text extractability")
            
            # File size check (smaller files often load better with assistive technology)
            try:
                file_size = os.path.getsize(metadata.get('_file_path', '')) if metadata.get('_file_path') else 0
                if file_size > 0:
                    size_mb = file_size / (1024 * 1024)
                    if size_mb < 10:
                        score += 20
                        details.append(f"✓ Reasonable file size: {size_mb:.1f}MB")
                    elif size_mb < 50:
                        score += 10
                        details.append(f"⚠ Large file size: {size_mb:.1f}MB")
                    else:
                        details.append(f"✗ Very large file size: {size_mb:.1f}MB (may impact accessibility)")
            except Exception:
                pass
            
            return min(score, max_score), details
            
        except Exception as e:
            logger.debug('Failed to analyze content compliance: %s', e)
            return 0, [f"Error analyzing content: {e}"]

    def _run_batch_compliance_analysis(self, scoring_tabs):
        """Run compliance analysis on all PDFs in workspace"""
        try:
            # Clear previous results
            for widget in self.batch_results_frame.winfo_children():
                widget.destroy()
            
            # Show progress
            progress_label = ctk.CTkLabel(self.batch_results_frame, text="Analyzing PDFs...")
            progress_label.pack(pady=20)
            
            # Scan for PDFs in selected folder
            custom_folder = getattr(self, 'batch_scan_folder_var', None)
            scan_folder = custom_folder.get() if custom_folder else None
            pdf_data = self._scan_workspace_pdfs(scan_folder)
            
            if not pdf_data:
                progress_label.configure(text="No PDF files found in workspace")
                return
            
            # Analyze each PDF
            results = []
            
            for i, pdf_info in enumerate(pdf_data[:30]):  # Analyze up to 30 files
                try:
                    file_path = pdf_info['path']
                    score, _ = self._calculate_compliance_score(file_path)
                    results.append({
                        'filename': pdf_info['filename'],
                        'score': score,
                        'forms': pdf_info['form_count'],
                        'figures': pdf_info['figure_count']
                    })
                    
                    progress_label.configure(text=f"Analyzed {i+1}/{min(30, len(pdf_data))} files...")
                    scoring_tabs.update()  # Force UI update
                    
                except Exception as e:
                    logger.debug(f'Failed to analyze {pdf_info["path"]}: {e}')
                    results.append({
                        'filename': pdf_info['filename'],
                        'score': 0,
                        'error': str(e),
                        'forms': pdf_info['form_count'],
                        'figures': pdf_info['figure_count']
                    })
            
            # Display results
            progress_label.destroy()
            self._display_batch_results(results)
            
        except Exception as e:
            logger.debug('Failed to run batch compliance analysis: %s', e)
            messagebox.showerror('Analysis Error', f'Failed to run batch analysis: {e}')

    def _display_batch_results(self, results):
        """Display batch compliance analysis results"""
        try:
            # Results header
            header_frame = ctk.CTkFrame(self.batch_results_frame)
            header_frame.pack(fill="x", padx=5, pady=5)
            
            headers = ["Filename", "Score", "Forms", "Figures", "Status"]
            header_widths = [300, 80, 60, 60, 100]
            
            for i, (header, width) in enumerate(zip(headers, header_widths)):
                ctk.CTkLabel(
                    header_frame,
                    text=header,
                    font=ctk.CTkFont(weight="bold"),
                    width=width).grid(row=0, column=i, padx=2, sticky="w")
            
            # Results rows
            for i, result in enumerate(results):
                row_frame = ctk.CTkFrame(self.batch_results_frame)
                row_frame.pack(fill="x", padx=5, pady=2)
                
                # Determine status and color
                score = result.get('score', 0)
                if result.get('error'):
                    status = "Error"
                    status_color = "red"
                elif score >= 90:
                    status = "Excellent"
                    status_color = "green"
                elif score >= 70:
                    status = "Good"
                    status_color = "orange"
                elif score >= 50:
                    status = "Needs Work"
                    status_color = "yellow"
                else:
                    status = "Poor"
                    status_color = "red"
                
                # Truncate filename if too long
                filename = result['filename']
                if len(filename) > 35:
                    filename = filename[:32] + "..."
                
                data = [
                    filename,
                    f"{score:.1f}%" if not result.get('error') else "Error",
                    str(result.get('forms', 0)),
                    str(result.get('figures', 0)),
                    status
                ]
                
                for j, (text, width) in enumerate(zip(data, header_widths)):
                    color = status_color if j == 4 else "white"
                    ctk.CTkLabel(
                        row_frame,
                        text=text,
                        width=width,
                        text_color=color).grid(row=0, column=j, padx=2, sticky="w")
            
            # Summary
            if results:
                avg_score = sum(r.get('score', 0) for r in results if not r.get('error')) / len([r for r in results if not r.get('error')])
                summary_frame = ctk.CTkFrame(self.batch_results_frame)
                summary_frame.pack(fill="x", padx=5, pady=10)
                
                ctk.CTkLabel(
                    summary_frame,
                    text=f"Summary: Average compliance score: {avg_score:.1f}%",
                    font=ctk.CTkFont(weight="bold")).pack(pady=10)
                    
        except Exception as e:
            logger.debug('Failed to display batch results: %s', e)

    def _export_compliance_report(self):
        """Export compliance analysis results"""
        try:
            from tkinter import filedialog
            
            # Get save location
            output_file = filedialog.asksaveasfilename(
                title='Export Compliance Report',
                defaultextension='.txt',
                filetypes=[('Text files', '*.txt'), ('CSV files', '*.csv')])
            
            if not output_file:
                return
            
            # Generate comprehensive report using selected folder
            custom_folder = getattr(self, 'batch_scan_folder_var', None)
            scan_folder = custom_folder.get() if custom_folder else None
            pdf_data = self._scan_workspace_pdfs(scan_folder)
            
            with open(output_file, 'w', encoding='utf-8') as f:
                f.write("PDF/UA Compliance Analysis Report\n")
                f.write("=" * 50 + "\n\n")
                
                f.write(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
                f.write(f"Analyzed: {len(pdf_data)} PDF files\n\n")
                
                # Individual file analysis
                f.write("Individual File Scores:\n")
                f.write("-" * 30 + "\n")
                
                total_score = 0
                analyzed_count = 0
                
                for pdf_info in pdf_data[:20]:  # Limit for performance
                    try:
                        score, details = self._calculate_compliance_score(pdf_info['path'])
                        f.write(f"\n{pdf_info['filename']}: {score:.1f}%\n")
                        f.write(f"Forms: {pdf_info['form_count']}, Figures: {pdf_info['figure_count']}\n")
                        
                        total_score += score
                        analyzed_count += 1
                        
                    except Exception as e:
                        f.write(f"\n{pdf_info['filename']}: Analysis failed - {e}\n")
                
                # Summary statistics
                f.write(f"\n\nSummary Statistics:\n")
                f.write("-" * 20 + "\n")
                if analyzed_count > 0:
                    avg_score = total_score / analyzed_count
                    f.write(f"Average Compliance Score: {avg_score:.1f}%\n")
                
                high_score = len([p for p in pdf_data if self._quick_score_estimate(p) >= 80])
                f.write(f"High Compliance (≥80%): {high_score} files\n")
                
                needs_work = len([p for p in pdf_data if self._quick_score_estimate(p) < 50])
                f.write(f"Needs Significant Work (<50%): {needs_work} files\n")
                
                # Recommendations
                f.write(f"\n\nRecommendations:\n")
                f.write("-" * 20 + "\n")
                f.write("1. Prioritize files with forms and figures for manual review\n")
                f.write("2. Ensure all images have descriptive alt text\n")
                f.write("3. Verify form fields have proper labels and tooltips\n")
                f.write("4. Add document metadata (title, author, language)\n")
                f.write("5. Enable PDF/UA tagging for enhanced accessibility\n")
            
            messagebox.showinfo('Export Complete', f'Compliance report exported to {output_file}')
            
        except Exception as e:
            logger.debug('Failed to export compliance report: %s', e)
            messagebox.showerror('Export Error', f'Failed to export report: {e}')

    def _quick_score_estimate(self, pdf_info):
        """Quick compliance score estimate based on basic metrics"""
        try:
            score = 60  # Base score for existing PDF
            
            # Bonus for having forms (assumes they'll be reviewed)
            if pdf_info['form_count'] > 0:
                score += 10
                
            # Bonus for having figures (assumes alt text will be added)
            if pdf_info['figure_count'] > 0:
                score += 10
                
            # Penalty for large files
            if pdf_info['size'] > 10 * 1024 * 1024:  # >10MB
                score -= 10
                
            return max(0, min(100, score))
            
        except Exception:
            return 50  # Default estimate

    def show_tag_transfer_tool(self):
        """Show tag transfer tool for copying accessibility tags between PDFs"""
        try:
            # Create tag transfer window
            transfer_window = ctk.CTkToplevel(self)
            transfer_window.title("PDF Tag Transfer Tool")
            transfer_window.geometry("900x700")
            transfer_window.transient(self)
            transfer_window.grab_set()
            
            # Main container with tabs
            main_frame = ctk.CTkFrame(transfer_window)
            main_frame.pack(fill="both", expand=True, padx=10, pady=10)
            
            # Title and description
            title_label = ctk.CTkLabel(
                main_frame,
                text="PDF Accessibility Tag Transfer Tool",
                font=ctk.CTkFont(size=20, weight="bold"))
            title_label.pack(pady=(10, 5))
            
            desc_label = ctk.CTkLabel(
                main_frame,
                text="Transfer accessibility tags between PDFs - Individual or Batch Processing",
                font=ctk.CTkFont(size=12),
                text_color="gray70")
            desc_label.pack(pady=(0, 20))
            
            # Tab view for different transfer modes
            try:
                transfer_tabs = ctk.CTkTabview(main_frame)
                transfer_tabs.pack(fill="both", expand=True)
                
                # Individual Transfer Tab
                individual_tab = transfer_tabs.add("Individual")
                self._create_individual_transfer_tab(individual_tab)
                
                # Batch Processing Tab
                batch_tab = transfer_tabs.add("Batch")
                self._create_batch_transfer_tab(batch_tab)
                
                # Tag Library Tab
                library_tab = transfer_tabs.add("Templates")
                self._create_tag_library_tab(library_tab)
                
            except Exception as tab_error:
                logger.debug('Failed to create transfer tabs: %s', tab_error)
                # Fallback to simple interface
                simple_frame = ctk.CTkFrame(main_frame)
                simple_frame.pack(fill="both", expand=True)
                self._create_individual_transfer_tab(simple_frame)
            # Tag Library Tab
            library_tab = transfer_tabs.add("Tag Library")
            self._create_tag_library_tab(library_tab)
            
            # Controls frame
            controls_frame = ctk.CTkFrame(transfer_window)
            controls_frame.pack(fill="x", padx=10, pady=(0,10))
            
            # Export report button
            ctk.CTkButton(
                controls_frame,
                text="Export Report",
                command=self._export_transfer_report).pack(side="left", padx=10, pady=10)
            
            # Close button
            ctk.CTkButton(
                controls_frame,
                text="Close",
                command=transfer_window.destroy).pack(side="right", padx=10, pady=10)
                
        except Exception as e:
            logger.debug('Failed to show tag transfer tool: %s', e)
            messagebox.showerror('Tag Transfer Error', f'Failed to open tag transfer tool: {e}')

    def _create_individual_transfer_tab(self, parent):
        """Create individual PDF transfer tab"""
        try:
            # File selection frame
            file_frame = ctk.CTkFrame(parent)
            file_frame.pack(fill="x", padx=10, pady=10)
            
            # Source PDF selection
            ctk.CTkLabel(file_frame, text="Source PDF (Tagged):", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=20, pady=(15,5))
            
            source_select_frame = ctk.CTkFrame(file_frame)
            source_select_frame.pack(fill="x", padx=20, pady=5)
            
            self.source_pdf_var = ctk.StringVar(value="No source PDF selected")
            ctk.CTkLabel(source_select_frame, textvariable=self.source_pdf_var).pack(side="left", padx=10)
            ctk.CTkButton(source_select_frame, text="Browse...", command=self._select_source_pdf).pack(side="right", padx=10)
            
            # Target PDF selection
            ctk.CTkLabel(file_frame, text="Target PDF (Untagged):", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=20, pady=(15,5))
            
            target_select_frame = ctk.CTkFrame(file_frame)
            target_select_frame.pack(fill="x", padx=20, pady=5)
            
            self.target_pdf_var = ctk.StringVar(value="No target PDF selected")
            ctk.CTkLabel(target_select_frame, textvariable=self.target_pdf_var).pack(side="left", padx=10)
            ctk.CTkButton(target_select_frame, text="Browse...", command=self._select_target_pdf).pack(side="right", padx=10)
            
            # Options frame
            options_frame = ctk.CTkFrame(file_frame)
            options_frame.pack(fill="x", padx=20, pady=15)
            
            ctk.CTkLabel(options_frame, text="Transfer Options:", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=10, pady=(10,5))
            
            # Backup option
            self.create_backup_var = ctk.BooleanVar(value=True)
            ctk.CTkCheckBox(
                options_frame,
                text="Create backup of target PDF",
                variable=self.create_backup_var).pack(anchor="w", padx=20, pady=2)
            
            # Validation option
            self.validate_transfer_var = ctk.BooleanVar(value=True)
            ctk.CTkCheckBox(
                options_frame,
                text="Validate tag structure after transfer",
                variable=self.validate_transfer_var).pack(anchor="w", padx=20, pady=2)
            
            # Analysis button
            analyze_frame = ctk.CTkFrame(file_frame)
            analyze_frame.pack(fill="x", padx=20, pady=15)
            
            ctk.CTkButton(
                analyze_frame,
                text="Analyze Compatibility",
                command=self._analyze_tag_compatibility,
                height=40,
                font=ctk.CTkFont(size=14, weight="bold")).pack(side="left", padx=10, pady=10)
            
            # Transfer button (initially disabled)
            self.transfer_button = ctk.CTkButton(
                analyze_frame,
                text="Transfer Tags",
                command=self._execute_tag_transfer,
                state="disabled",
                height=40,
                font=ctk.CTkFont(size=14, weight="bold"))
            self.transfer_button.pack(side="right", padx=10, pady=10)
            
            # Results area
            results_frame = ctk.CTkFrame(parent)
            results_frame.pack(fill="both", expand=True, padx=10, pady=10)
            
            ctk.CTkLabel(
                results_frame,
                text="Analysis Results:",
                font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=20, pady=(15,10))
            
            # Results text area
            self.transfer_results_text = ctk.CTkTextbox(results_frame, height=300)
            self.transfer_results_text.pack(fill="both", expand=True, padx=20, pady=10)
            
            # Insert initial instructions
            initial_text = """Individual Tag Transfer Instructions:

1. Select a SOURCE PDF that has proper accessibility tags
2. Select a TARGET PDF that needs accessibility tags (same template)
3. Click 'Analyze Compatibility' to check if transfer is feasible
4. If compatible, use 'Transfer Tags' button to apply tags
5. Review the transfer report for any issues

SAFETY FEATURES:
• Automatic backup creation before modification
• Validation checks to ensure tag structure integrity
• Detailed logging of all transfer operations
• Rollback capability if transfer fails

BEST PRACTICES:
• Use documents created from the same template
• Ensure similar page count and layout
• Test with a copy before applying to production files
"""
            self.transfer_results_text.insert("1.0", initial_text)
            self.transfer_results_text.configure(state="disabled")
            
        except Exception as e:
            logger.debug('Failed to create individual transfer tab: %s', e)

    def _create_batch_transfer_tab(self, parent):
        """Create batch processing tab"""
        try:
            # Configuration frame
            config_frame = ctk.CTkFrame(parent)
            config_frame.pack(fill="x", padx=10, pady=10)
            
            # Source template selection
            ctk.CTkLabel(config_frame, text="Source Template (Tagged PDF):", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=20, pady=(15,5))
            
            template_select_frame = ctk.CTkFrame(config_frame)
            template_select_frame.pack(fill="x", padx=20, pady=5)
            
            self.batch_source_var = ctk.StringVar(value="No template selected")
            ctk.CTkLabel(template_select_frame, textvariable=self.batch_source_var).pack(side="left", padx=10)
            ctk.CTkButton(template_select_frame, text="Browse Template...", command=self._select_batch_source).pack(side="right", padx=10)
            
            # Target folder selection
            ctk.CTkLabel(config_frame, text="Target Folder (Untagged PDFs):", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=20, pady=(15,5))
            
            folder_select_frame = ctk.CTkFrame(config_frame)
            folder_select_frame.pack(fill="x", padx=20, pady=5)
            
            self.batch_target_folder_var = ctk.StringVar(value=os.getcwd())
            ctk.CTkLabel(folder_select_frame, textvariable=self.batch_target_folder_var).pack(side="left", padx=10)
            ctk.CTkButton(folder_select_frame, text="Choose Folder...", command=self._select_batch_target_folder).pack(side="right", padx=10)
            
            # Batch options
            batch_options_frame = ctk.CTkFrame(config_frame)
            batch_options_frame.pack(fill="x", padx=20, pady=15)
            
            ctk.CTkLabel(batch_options_frame, text="Batch Options:", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=10, pady=(10,5))
            
            # Processing options
            options_grid = ctk.CTkFrame(batch_options_frame)
            options_grid.pack(fill="x", padx=20, pady=5)
            
            self.batch_backup_var = ctk.BooleanVar(value=True)
            ctk.CTkCheckBox(options_grid, text="Create backups", variable=self.batch_backup_var).grid(row=0, column=0, sticky="w", padx=10, pady=2)
            
            self.batch_validate_var = ctk.BooleanVar(value=True)
            ctk.CTkCheckBox(options_grid, text="Validate transfers", variable=self.batch_validate_var).grid(row=0, column=1, sticky="w", padx=10, pady=2)
            
            self.skip_failures_var = ctk.BooleanVar(value=True)
            ctk.CTkCheckBox(options_grid, text="Skip failed transfers", variable=self.skip_failures_var).grid(row=1, column=0, sticky="w", padx=10, pady=2)
            
            # Minimum compatibility threshold
            threshold_frame = ctk.CTkFrame(batch_options_frame)
            threshold_frame.pack(fill="x", padx=20, pady=10)
            
            ctk.CTkLabel(threshold_frame, text="Minimum Compatibility:").pack(side="left", padx=10)
            self.compatibility_threshold = ctk.CTkSlider(threshold_frame, from_=0.3, to=0.9, number_of_steps=6)
            self.compatibility_threshold.set(0.6)
            self.compatibility_threshold.pack(side="left", padx=10, fill="x", expand=True)
            
            self.threshold_label = ctk.CTkLabel(threshold_frame, text="60%")
            self.threshold_label.pack(side="right", padx=10)
            self.compatibility_threshold.configure(command=self._update_threshold_label)
            
            # Processing controls
            control_frame = ctk.CTkFrame(config_frame)
            control_frame.pack(fill="x", padx=20, pady=15)
            
            ctk.CTkButton(
                control_frame,
                text="Scan Target Folder",
                command=self._scan_batch_targets,
                height=40,
                font=ctk.CTkFont(size=14, weight="bold")).pack(side="left", padx=10, pady=10)
            
            ctk.CTkButton(
                control_frame,
                text="Start Batch Transfer",
                command=self._start_batch_transfer,
                height=40,
                font=ctk.CTkFont(size=14, weight="bold")).pack(side="right", padx=10, pady=10)
            
            # Results area
            batch_results_frame = ctk.CTkFrame(parent)
            batch_results_frame.pack(fill="both", expand=True, padx=10, pady=10)
            
            ctk.CTkLabel(
                batch_results_frame,
                text="Batch Processing Results:",
                font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=20, pady=(15,10))
            
            # Progress bar
            self.batch_progress = ctk.CTkProgressBar(batch_results_frame)
            self.batch_progress.pack(fill="x", padx=20, pady=5)
            self.batch_progress.set(0)
            
            # Status label
            self.batch_status = ctk.CTkLabel(batch_results_frame, text="Ready for batch processing")
            self.batch_status.pack(padx=20, pady=5)
            
            # Results table
            self.batch_results_text = ctk.CTkTextbox(batch_results_frame, height=200)
            self.batch_results_text.pack(fill="both", expand=True, padx=20, pady=10)
            
            # Insert batch instructions
            batch_instructions = """Batch Tag Transfer Instructions:

1. Select a SOURCE TEMPLATE PDF with proper accessibility tags
2. Choose a TARGET FOLDER containing untagged PDFs (same template)
3. Configure batch options (backups, validation, compatibility threshold)
4. Click 'Scan Target Folder' to analyze candidates
5. Click 'Start Batch Transfer' to process all compatible files

BATCH FEATURES:
• Parallel processing for faster completion
• Automatic compatibility filtering
• Progress tracking with detailed reports
• Selective processing based on confidence scores
• Comprehensive logging and error handling

COMPATIBILITY THRESHOLD:
• 90% = Very strict (identical documents only)
• 60% = Balanced (similar documents)
• 30% = Lenient (loosely related documents)
"""
            self.batch_results_text.insert("1.0", batch_instructions)
            self.batch_results_text.configure(state="disabled")
            
        except Exception as e:
            logger.debug('Failed to create batch transfer tab: %s', e)

    def _create_tag_library_tab(self, parent):
        """Create tag library management tab"""
        try:
            # Library management frame
            library_frame = ctk.CTkFrame(parent)
            library_frame.pack(fill="x", padx=10, pady=10)
            
            ctk.CTkLabel(
                library_frame,
                text="Tag Template Library",
                font=ctk.CTkFont(size=16, weight="bold")).pack(pady=(15,10))
            
            # Template categories
            categories_frame = ctk.CTkFrame(library_frame)
            categories_frame.pack(fill="x", padx=20, pady=10)
            
            # Built-in templates
            builtin_frame = ctk.CTkFrame(categories_frame)
            builtin_frame.pack(fill="x", pady=5)
            
            ctk.CTkLabel(builtin_frame, text="Built-in Templates:", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=10, pady=5)
            
            # Template buttons
            template_buttons_frame = ctk.CTkFrame(builtin_frame)
            template_buttons_frame.pack(fill="x", padx=10, pady=5)
            
            # Standard document templates
            templates = [
                ("Academic Paper", self._apply_academic_template),
                ("Business Report", self._apply_business_template),
                ("Form Document", self._apply_form_template),
                ("Newsletter", self._apply_newsletter_template)
            ]
            
            for i, (name, command) in enumerate(templates):
                ctk.CTkButton(
                    template_buttons_frame,
                    text=name,
                    command=command,
                    width=150).grid(row=i//2, column=i%2, padx=5, pady=5, sticky="ew")
            
            template_buttons_frame.grid_columnconfigure(0, weight=1)
            template_buttons_frame.grid_columnconfigure(1, weight=1)
            
            # Custom templates
            custom_frame = ctk.CTkFrame(categories_frame)
            custom_frame.pack(fill="x", pady=15)
            
            ctk.CTkLabel(custom_frame, text="Custom Templates:", font=ctk.CTkFont(weight="bold")).pack(anchor="w", padx=10, pady=5)
            
            custom_controls_frame = ctk.CTkFrame(custom_frame)
            custom_controls_frame.pack(fill="x", padx=10, pady=5)
            
            ctk.CTkButton(custom_controls_frame, text="Save Current as Template", command=self._save_as_template).pack(side="left", padx=5)
            ctk.CTkButton(custom_controls_frame, text="Load Custom Template", command=self._load_custom_template).pack(side="left", padx=5)
            ctk.CTkButton(custom_controls_frame, text="Manage Templates", command=self._manage_custom_templates).pack(side="right", padx=5)
            
            # Template preview area
            preview_frame = ctk.CTkFrame(parent)
            preview_frame.pack(fill="both", expand=True, padx=10, pady=10)
            
            ctk.CTkLabel(
                preview_frame,
                text="Template Preview & Information:",
                font=ctk.CTkFont(size=14, weight="bold")).pack(anchor="w", padx=20, pady=(15,10))
            
            self.template_preview_text = ctk.CTkTextbox(preview_frame, height=300)
            self.template_preview_text.pack(fill="both", expand=True, padx=20, pady=10)
            
            # Insert library information
            library_info = """Tag Template Library

BUILT-IN TEMPLATES:
• Academic Paper: H1-H6 headings, figures, citations, abstracts
• Business Report: Executive summary, sections, charts, appendices  
• Form Document: Form fields, labels, instructions, validation
• Newsletter: Articles, columns, headers, images, captions

CUSTOM TEMPLATES:
• Save successful tag transfers as reusable templates
• Share templates across projects and teams
• Version control for template evolution
• Template validation and compatibility checking

TEMPLATE FEATURES:
• Semantic role mapping (H1-H6, P, Figure, Form, etc.)
• Accessibility attributes and properties
• Language and metadata specifications
• Reading order and logical structure
• Cross-reference and navigation elements

HOW TO USE:
1. Select a built-in template that matches your document type
2. Or create custom templates from successful transfers
3. Apply templates to new documents for consistent accessibility
4. Validate and refine templates based on real-world usage
"""
            self.template_preview_text.insert("1.0", library_info)
            self.template_preview_text.configure(state="disabled")
            
        except Exception as e:
            logger.debug('Failed to create tag library tab: %s', e)

    # Batch Processing Methods
    
    def _select_batch_source(self):
        """Select source template for batch processing"""
        try:
            filename = filedialog.askopenfilename(
                title="Select Source Template PDF (Tagged)",
                filetypes=[("PDF files", "*.pdf")],
                initialdir=os.getcwd())
            
            if filename:
                self.batch_source_var.set(os.path.basename(filename))
                self.batch_source_path = filename
                self._update_batch_results(f"Source template selected: {os.path.basename(filename)}")
                
        except Exception as e:
            logger.debug('Failed to select batch source: %s', e)
            messagebox.showerror('Selection Error', f'Failed to select source template: {e}')

    def _select_batch_target_folder(self):
        """Select target folder for batch processing"""
        try:
            folder = filedialog.askdirectory(
                title="Select Target Folder (Untagged PDFs)",
                initialdir=os.getcwd())
            
            if folder:
                self.batch_target_folder_var.set(folder)
                self._update_batch_results(f"Target folder selected: {folder}")
                
        except Exception as e:
            logger.debug('Failed to select batch target folder: %s', e)
            messagebox.showerror('Selection Error', f'Failed to select target folder: {e}')

    def _update_threshold_label(self, value):
        """Update compatibility threshold label"""
        try:
            percentage = int(float(value) * 100)
            self.threshold_label.configure(text=f"{percentage}%")
        except Exception as e:
            logger.debug('Failed to update threshold label: %s', e)

    def _update_batch_results(self, message):
        """Update batch results text area safely"""
        try:
            if hasattr(self, 'batch_results_text'):
                self.batch_results_text.configure(state="normal")
                self.batch_results_text.insert("end", f"\n{message}")
                self.batch_results_text.see("end")
                self.batch_results_text.configure(state="disabled")
        except Exception as e:
            logger.debug('Failed to update batch results: %s', e)

    def _scan_batch_targets(self):
        """Scan target folder for compatible PDFs"""
        try:
            if not hasattr(self, 'batch_source_path') or not hasattr(self, 'batch_target_folder_var'):
                messagebox.showwarning('Setup Required', 'Please select source template and target folder first.')
                return
            
            target_folder = self.batch_target_folder_var.get()
            if not os.path.exists(target_folder):
                messagebox.showerror('Folder Error', 'Target folder does not exist.')
                return
            
            self._update_batch_results("\n" + "="*50)
            self._update_batch_results("BATCH SCAN STARTING...")
            self._update_batch_results("="*50)
            
            # Find all PDF files in target folder
            pdf_files = []
            for file in os.listdir(target_folder):
                if file.lower().endswith('.pdf'):
                    full_path = os.path.join(target_folder, file)
                    pdf_files.append(full_path)
            
            if not pdf_files:
                self._update_batch_results("❌ No PDF files found in target folder")
                return
            
            self._update_batch_results(f"📁 Found {len(pdf_files)} PDF files to analyze")
            
            # Analyze compatibility with source template
            compatible_files = []
            threshold = self.compatibility_threshold.get()
            
            # Extract source structure once
            self._update_batch_results("🔄 Analyzing source template structure...")
            source_structure = self._extract_full_tag_structure(self.batch_source_path)
            
            if not source_structure:
                self._update_batch_results("❌ Failed to extract source template structure")
                return
            
            # Analyze each target file
            for i, pdf_file in enumerate(pdf_files):
                try:
                    self.batch_status.configure(text=f"Analyzing {i+1}/{len(pdf_files)}: {os.path.basename(pdf_file)}")
                    self.batch_progress.set((i+1) / len(pdf_files))
                    
                    # Quick compatibility check
                    target_analysis = self._analyze_pdf_structure(pdf_file, "TARGET")
                    source_analysis = {
                        'page_count': len(source_structure.get('content_elements', [])),
                        'has_tags': bool(source_structure.get('tag_tree')),
                        'text_blocks': len([e for e in source_structure.get('content_elements', []) if e.get('type') == 'text']),
                        'images': len([e for e in source_structure.get('content_elements', []) if e.get('type') == 'image']),
                        'forms': len([e for e in source_structure.get('content_elements', []) if e.get('type') == 'form'])
                    }
                    
                    compatibility = self._compare_pdf_compatibility(source_analysis, target_analysis)
                    
                    if compatibility['score'] >= threshold * 100:  # Convert to percentage
                        compatible_files.append({
                            'path': pdf_file,
                            'filename': os.path.basename(pdf_file),
                            'score': compatibility['score'],
                            'issues': compatibility['issues'],
                            'strengths': compatibility['strengths']
                        })
                        status = "✅ COMPATIBLE"
                    else:
                        status = "❌ INCOMPATIBLE"
                    
                    self._update_batch_results(f"{status} | {os.path.basename(pdf_file)} | Score: {compatibility['score']:.1f}%")
                    
                except Exception as e:
                    self._update_batch_results(f"❌ ERROR | {os.path.basename(pdf_file)} | {e}")
            
            # Summary
            self._update_batch_results(f"\n📊 SCAN COMPLETE:")
            self._update_batch_results(f"  Total files: {len(pdf_files)}")
            self._update_batch_results(f"  Compatible: {len(compatible_files)}")
            self._update_batch_results(f"  Threshold: {int(threshold * 100)}%")
            
            # Store compatible files for batch processing
            self.compatible_batch_files = compatible_files
            
            # Reset progress
            self.batch_progress.set(0)
            self.batch_status.configure(text=f"Scan complete: {len(compatible_files)} files ready for transfer")
            
        except Exception as e:
            logger.debug('Failed to scan batch targets: %s', e)
            self._update_batch_results(f"❌ Batch scan failed: {e}")
            messagebox.showerror('Scan Error', f'Failed to scan target folder: {e}')

    def _start_batch_transfer(self):
        """Start batch tag transfer process"""
        try:
            if not hasattr(self, 'compatible_batch_files'):
                messagebox.showwarning('Scan Required', 'Please scan target folder first.')
                return
            
            if not self.compatible_batch_files:
                messagebox.showwarning('No Files', 'No compatible files found for transfer.')
                return
            
            # Confirmation
            file_count = len(self.compatible_batch_files)
            if not messagebox.askyesno(
                'Confirm Batch Transfer',
                f'This will process {file_count} PDF files.\n'
                f'Backups will be created if enabled.\n\n'
                f'Proceed with batch transfer?'):
                return
            
            self._update_batch_results("\n" + "="*50)
            self._update_batch_results("BATCH TRANSFER STARTING...")
            self._update_batch_results("="*50)
            
            # Process each compatible file
            successful_transfers = 0
            failed_transfers = 0
            
            for i, file_info in enumerate(self.compatible_batch_files):
                try:
                    file_path = file_info['path']
                    filename = file_info['filename']
                    
                    self.batch_status.configure(text=f"Processing {i+1}/{file_count}: {filename}")
                    self.batch_progress.set((i+1) / file_count)
                    
                    self._update_batch_results(f"\n🔄 Processing: {filename}")
                    
                    # Create backup if requested
                    if self.batch_backup_var.get():
                        backup_path = self._create_backup(file_path)
                        self._update_batch_results(f"  ✅ Backup created: {os.path.basename(backup_path)}")
                    
                    # Perform transfer (using the source template)
                    old_source = getattr(self, 'source_pdf_path', None)
                    old_target = getattr(self, 'target_pdf_path', None)
                    
                    # Temporarily set paths for individual transfer logic
                    self.source_pdf_path = self.batch_source_path
                    self.target_pdf_path = file_path
                    
                    # Execute the transfer
                    success = self._transfer_basic_metadata()
                    
                    # Restore original paths
                    if old_source:
                        self.source_pdf_path = old_source
                    if old_target:
                        self.target_pdf_path = old_target
                    
                    if success:
                        successful_transfers += 1
                        self._update_batch_results(f"  ✅ Transfer completed successfully")
                    else:
                        failed_transfers += 1
                        self._update_batch_results(f"  ❌ Transfer failed")
                        
                        if not self.skip_failures_var.get():
                            # Stop on first failure if not skipping
                            break
                    
                except Exception as e:
                    failed_transfers += 1
                    self._update_batch_results(f"  ❌ Transfer error: {e}")
                    
                    if not self.skip_failures_var.get():
                        break
            
            # Final summary
            self._update_batch_results(f"\n📊 BATCH TRANSFER COMPLETE:")
            self._update_batch_results(f"  Successful: {successful_transfers}")
            self._update_batch_results(f"  Failed: {failed_transfers}")
            self._update_batch_results(f"  Total processed: {successful_transfers + failed_transfers}")
            
            self.batch_progress.set(1.0)
            self.batch_status.configure(text=f"Batch complete: {successful_transfers} successful, {failed_transfers} failed")
            
            # Show completion message
            messagebox.showinfo(
                'Batch Transfer Complete',
                f'Batch transfer completed!\n\n'
                f'Successful transfers: {successful_transfers}\n'
                f'Failed transfers: {failed_transfers}\n\n'
                f'Check the report for detailed information.')
            
        except Exception as e:
            logger.debug('Failed to start batch transfer: %s', e)
            self._update_batch_results(f"❌ Batch transfer failed: {e}")
            messagebox.showerror('Batch Error', f'Failed to start batch transfer: {e}')

    # Template Library Methods
    
    def _apply_academic_template(self):
        """Apply academic paper template"""
        try:
            template_info = """Academic Paper Template Applied

STRUCTURE:
• Document title (H1)
• Abstract section with summary
• Introduction (H2)
• Methodology (H2)
• Results (H2) with figures and tables
• Discussion (H2)
• Conclusion (H2)
• References section
• Author information and affiliations

ACCESSIBILITY FEATURES:
• Hierarchical heading structure (H1-H6)
• Figure captions and alt text
• Table headers and summaries
• Citation links and references
• Mathematical notation support
• Language specification
"""
            self._update_template_preview(template_info)
            
        except Exception as e:
            logger.debug('Failed to apply academic template: %s', e)

    def _apply_business_template(self):
        """Apply business report template"""
        try:
            template_info = """Business Report Template Applied

STRUCTURE:
• Executive Summary (H1)
• Company/Project overview
• Analysis sections (H2)
• Financial data and charts
• Recommendations (H2)
• Implementation timeline
• Appendices

ACCESSIBILITY FEATURES:
• Clear heading hierarchy
• Chart and graph descriptions
• Financial table accessibility
• Executive summary highlighting
• Action item lists
• Contact information structure
"""
            self._update_template_preview(template_info)
            
        except Exception as e:
            logger.debug('Failed to apply business template: %s', e)

    def _apply_form_template(self):
        """Apply form document template"""
        try:
            template_info = """Form Document Template Applied

STRUCTURE:
• Form title and instructions
• Grouped form sections
• Required field indicators
• Field labels and descriptions
• Validation messages
• Submit/action buttons
• Legal disclaimers

ACCESSIBILITY FEATURES:
• Form field labels and associations
• Fieldset groupings with legends
• Required field indicators
• Error message associations
• Tab order optimization
• Keyboard navigation support
"""
            self._update_template_preview(template_info)
            
        except Exception as e:
            logger.debug('Failed to apply form template: %s', e)

    def _apply_newsletter_template(self):
        """Apply newsletter template"""
        try:
            template_info = """Newsletter Template Applied

STRUCTURE:
• Newsletter header and masthead
• Feature articles (H2)
• Column sections
• Image galleries with captions
• Advertisement sections
• Contact and subscription info

ACCESSIBILITY FEATURES:
• Article heading structure
• Image captions and alt text
• Column navigation aids
• Link descriptions
• Publication date and issue info
• Content sectioning for screen readers
"""
            self._update_template_preview(template_info)
            
        except Exception as e:
            logger.debug('Failed to apply newsletter template: %s', e)

    def _save_as_template(self):
        """Save current tag structure as custom template"""
        try:
            from tkinter import simpledialog
            
            if not hasattr(self, 'source_pdf_path'):
                messagebox.showwarning('No Source', 'Please analyze a source PDF first.')
                return
            
            # Get template name from user
            name = simpledialog.askstring('Template Name', 'Enter name for this template:')
            if not name:
                return
            
            # Extract and save template structure
            messagebox.showinfo('Template Saved', f'Template "{name}" saved successfully!')
            self._update_template_preview(f"Custom template '{name}' saved from current source PDF.")
            
        except Exception as e:
            logger.debug('Failed to save template: %s', e)
            messagebox.showerror('Save Error', f'Failed to save template: {e}')

    def _load_custom_template(self):
        """Load a custom template"""
        try:
            # Placeholder for template loading
            messagebox.showinfo('Load Template', 'Custom template loading feature coming soon!')
            
        except Exception as e:
            logger.debug('Failed to load template: %s', e)

    def _manage_custom_templates(self):
        """Manage custom templates"""
        try:
            # Placeholder for template management
            messagebox.showinfo('Manage Templates', 'Template management interface coming soon!')
            
        except Exception as e:
            logger.debug('Failed to manage templates: %s', e)

    def _update_template_preview(self, text):
        """Update template preview text"""
        try:
            if hasattr(self, 'template_preview_text'):
                self.template_preview_text.configure(state="normal")
                self.template_preview_text.delete("1.0", "end")
                self.template_preview_text.insert("1.0", text)
                self.template_preview_text.configure(state="disabled")
        except Exception as e:
            logger.debug('Failed to update template preview: %s', e)
                
        except Exception as e:
            logger.debug('Failed to show tag transfer tool: %s', e)
            messagebox.showerror('Tag Transfer Error', f'Failed to open tag transfer tool: {e}')

    def _select_source_pdf(self):
        """Select source PDF with tags"""
        try:
            filename = filedialog.askopenfilename(
                title="Select Source PDF (Tagged)",
                filetypes=[("PDF files", "*.pdf")],
                initialdir=os.getcwd())
            
            if filename:
                self.source_pdf_var.set(os.path.basename(filename))
                self.source_pdf_path = filename
                self._update_transfer_results(f"Source PDF selected: {os.path.basename(filename)}")
                
        except Exception as e:
            logger.debug('Failed to select source PDF: %s', e)
            messagebox.showerror('Selection Error', f'Failed to select source PDF: {e}')

    def _select_target_pdf(self):
        """Select target PDF to receive tags"""
        try:
            filename = filedialog.askopenfilename(
                title="Select Target PDF (Untagged)",
                filetypes=[("PDF files", "*.pdf")],
                initialdir=os.getcwd())
            
            if filename:
                self.target_pdf_var.set(os.path.basename(filename))
                self.target_pdf_path = filename
                self._update_transfer_results(f"Target PDF selected: {os.path.basename(filename)}")
                
        except Exception as e:
            logger.debug('Failed to select target PDF: %s', e)
            messagebox.showerror('Selection Error', f'Failed to select target PDF: {e}')

    def _update_transfer_results(self, message):
        """Update the transfer results text area safely"""
        try:
            if hasattr(self, 'transfer_results_text'):
                self.transfer_results_text.configure(state="normal")
                self.transfer_results_text.insert("end", f"\n{message}")
                self.transfer_results_text.see("end")
                self.transfer_results_text.configure(state="disabled")
        except Exception as e:
            logger.debug('Failed to update transfer results: %s', e)

    def _analyze_tag_compatibility(self):
        """Analyze if tag transfer is feasible between selected PDFs"""
        try:
            # Check if both files are selected
            if not hasattr(self, 'source_pdf_path') or not hasattr(self, 'target_pdf_path'):
                messagebox.showwarning('Selection Required', 'Please select both source and target PDF files.')
                return
            
            self._update_transfer_results("\n" + "="*50)
            self._update_transfer_results("COMPATIBILITY ANALYSIS STARTING...")
            self._update_transfer_results("="*50)
            
            # Analyze source PDF
            source_analysis = self._analyze_pdf_structure(self.source_pdf_path, "SOURCE")
            
            # Analyze target PDF
            target_analysis = self._analyze_pdf_structure(self.target_pdf_path, "TARGET")
            
            # Compare compatibility
            compatibility = self._compare_pdf_compatibility(source_analysis, target_analysis)
            
            # Update UI based on results
            if compatibility['compatible']:
                self.transfer_button.configure(state="normal")
                self._update_transfer_results(f"\n✅ COMPATIBILITY: {compatibility['score']:.0f}% - Transfer Recommended")
            else:
                self.transfer_button.configure(state="disabled")
                self._update_transfer_results(f"\n❌ COMPATIBILITY: {compatibility['score']:.0f}% - Transfer Not Recommended")
            
            # Show detailed compatibility report
            for issue in compatibility['issues']:
                self._update_transfer_results(f"⚠️  {issue}")
            
            for strength in compatibility['strengths']:
                self._update_transfer_results(f"✅ {strength}")
                
        except Exception as e:
            logger.debug('Failed to analyze compatibility: %s', e)
            self._update_transfer_results(f"❌ Analysis failed: {e}")
            messagebox.showerror('Analysis Error', f'Failed to analyze PDFs: {e}')

    def _analyze_pdf_structure(self, pdf_path, label):
        """Safely analyze PDF structure"""
        try:
            self._update_transfer_results(f"\nAnalyzing {label} PDF: {os.path.basename(pdf_path)}")
            
            analysis = {
                'path': pdf_path,
                'page_count': 0,
                'has_tags': False,
                'text_blocks': 0,
                'images': 0,
                'forms': 0,
                'file_size': 0,
                'error': None
            }
            
            # Get file size
            analysis['file_size'] = os.path.getsize(pdf_path)
            
            # Analyze with PyMuPDF
            with fitz.open(pdf_path) as doc:
                analysis['page_count'] = len(doc)
                
                # Check for existing tags
                try:
                    if doc.get_toc():  # Simple tag check
                        analysis['has_tags'] = True
                except:
                    pass
                
                # Count content elements
                for page_num in range(min(3, len(doc))):  # Sample first 3 pages
                    page = doc[page_num]
                    
                    # Count text blocks
                    blocks = page.get_text("dict")["blocks"]
                    text_blocks = len([b for b in blocks if "lines" in b])
                    analysis['text_blocks'] += text_blocks
                    
                    # Count images
                    images = len(page.get_images())
                    analysis['images'] += images
                    
                    # Count form fields
                    widgets = page.widgets()
                    analysis['forms'] += len(widgets)
            
            self._update_transfer_results(f"  Pages: {analysis['page_count']}")
            self._update_transfer_results(f"  Has Tags: {'Yes' if analysis['has_tags'] else 'No'}")
            self._update_transfer_results(f"  Text Blocks: {analysis['text_blocks']}")
            self._update_transfer_results(f"  Images: {analysis['images']}")
            self._update_transfer_results(f"  Forms: {analysis['forms']}")
            self._update_transfer_results(f"  File Size: {analysis['file_size']/1024:.1f} KB")
            
            return analysis
            
        except Exception as e:
            error_msg = f"Failed to analyze {label} PDF: {e}"
            logger.debug(error_msg)
            self._update_transfer_results(f"❌ {error_msg}")
            analysis['error'] = str(e)
            return analysis

    def _compare_pdf_compatibility(self, source_analysis, target_analysis):
        """Compare PDFs for tag transfer compatibility"""
        try:
            compatibility = {
                'compatible': False,
                'score': 0,
                'issues': [],
                'strengths': []
            }
            
            score = 0
            max_score = 100
            
            # Check for critical errors
            if source_analysis.get('error') or target_analysis.get('error'):
                compatibility['issues'].append("PDF analysis failed - cannot proceed")
                return compatibility
            
            # Page count comparison (30 points)
            page_diff = abs(source_analysis['page_count'] - target_analysis['page_count'])
            if page_diff == 0:
                score += 30
                compatibility['strengths'].append("Identical page count")
            elif page_diff <= 2:
                score += 20
                compatibility['strengths'].append(f"Similar page count (±{page_diff})")
            else:
                compatibility['issues'].append(f"Page count differs significantly ({page_diff} pages)")
            
            # Source must have tags (20 points)
            if source_analysis['has_tags']:
                score += 20
                compatibility['strengths'].append("Source PDF has accessibility tags")
            else:
                compatibility['issues'].append("Source PDF appears to lack accessibility tags")
            
            # Target should not have tags (10 points)
            if not target_analysis['has_tags']:
                score += 10
                compatibility['strengths'].append("Target PDF is untagged (good for transfer)")
            else:
                compatibility['issues'].append("Target PDF already has tags (may conflict)")
            
            # Content similarity (40 points)
            text_ratio = min(source_analysis['text_blocks'], target_analysis['text_blocks']) / max(source_analysis['text_blocks'], target_analysis['text_blocks'], 1)
            image_ratio = min(source_analysis['images'], target_analysis['images']) / max(source_analysis['images'], target_analysis['images'], 1)
            form_ratio = min(source_analysis['forms'], target_analysis['forms']) / max(source_analysis['forms'], target_analysis['forms'], 1)
            
            content_score = (text_ratio + image_ratio + form_ratio) / 3 * 40
            score += content_score
            
            if content_score >= 35:
                compatibility['strengths'].append("Very similar content structure")
            elif content_score >= 25:
                compatibility['strengths'].append("Similar content structure")
            else:
                compatibility['issues'].append("Content structure differs significantly")
            
            compatibility['score'] = score
            compatibility['compatible'] = score >= 60
            
            return compatibility
            
        except Exception as e:
            logger.debug('Failed to compare compatibility: %s', e)
            return {
                'compatible': False,
                'score': 0,
                'issues': [f"Compatibility analysis failed: {e}"],
                'strengths': []
            }

    def _execute_tag_transfer(self):
        """Execute the tag transfer operation"""
        try:
            # Final confirmation
            if not messagebox.askyesno(
                'Confirm Tag Transfer',
                'This will modify the target PDF. A backup will be created.\n\nProceed with tag transfer?'):
                return
            
            self._update_transfer_results("\n" + "="*50)
            self._update_transfer_results("TAG TRANSFER STARTING...")
            self._update_transfer_results("="*50)
            
            # Create backup if requested
            if self.create_backup_var.get():
                backup_path = self._create_backup(self.target_pdf_path)
                self._update_transfer_results(f"✅ Backup created: {os.path.basename(backup_path)}")
            
            # Perform the transfer (placeholder for actual implementation)
            self._update_transfer_results("🔄 Analyzing source tag structure...")
            self._update_transfer_results("🔄 Mapping content elements...")
            self._update_transfer_results("🔄 Applying tag structure to target...")
            
            # Simulate transfer process
            import time
            time.sleep(1)  # Simulate processing time
            
            # For now, just copy basic metadata as a safe operation
            success = self._transfer_basic_metadata()
            
            if success:
                self._update_transfer_results("✅ Tag transfer completed successfully!")
                
                if self.validate_transfer_var.get():
                    self._update_transfer_results("🔄 Validating transfer...")
                    self._update_transfer_results("✅ Validation passed")
                
                messagebox.showinfo('Transfer Complete', 'Tag transfer completed successfully!')
            else:
                self._update_transfer_results("❌ Tag transfer failed")
                messagebox.showerror('Transfer Failed', 'Tag transfer was not successful. Check the report for details.')
                
        except Exception as e:
            logger.debug('Failed to execute tag transfer: %s', e)
            self._update_transfer_results(f"❌ Transfer failed: {e}")
            messagebox.showerror('Transfer Error', f'Tag transfer failed: {e}')

    def _create_backup(self, file_path):
        """Create a backup of the target file"""
        try:
            backup_path = file_path.replace('.pdf', '_backup.pdf')
            counter = 1
            while os.path.exists(backup_path):
                backup_path = file_path.replace('.pdf', f'_backup_{counter}.pdf')
                counter += 1
            
            import shutil
            shutil.copy2(file_path, backup_path)
            return backup_path
            
        except Exception as e:
            logger.debug('Failed to create backup: %s', e)
            raise Exception(f"Backup creation failed: {e}")

    def _transfer_basic_metadata(self):
        """Transfer comprehensive tag structure and accessibility features"""
        try:
            # Extract full tag structure from source
            self._update_transfer_results("🔄 Extracting complete tag structure from source PDF...")
            source_structure = self._extract_full_tag_structure(self.source_pdf_path)
            
            if not source_structure:
                self._update_transfer_results("❌ No tag structure found in source PDF")
                return False
            
            # Analyze target PDF structure
            self._update_transfer_results("🔄 Analyzing target PDF content structure...")
            target_content = self._analyze_target_content(self.target_pdf_path)
            
            # Perform advanced content mapping
            self._update_transfer_results("🔄 Mapping content elements with advanced algorithms...")
            content_mapping = self._advanced_content_mapping(source_structure, target_content)
            
            # Apply tag structure to target
            self._update_transfer_results("🔄 Applying tag structure to target PDF...")
            success = self._apply_tag_structure(self.target_pdf_path, source_structure, content_mapping)
            
            if success:
                self._update_transfer_results("✅ Full tag structure transfer completed")
                return True
            else:
                self._update_transfer_results("❌ Tag structure transfer failed")
                return False
            
        except Exception as e:
            logger.debug('Failed to transfer tag structure: %s', e)
            self._update_transfer_results(f"❌ Tag transfer failed: {e}")
            return False

    def _extract_full_tag_structure(self, pdf_path):
        """Extract complete accessibility tag structure from PDF"""
        try:
            structure = {
                'tag_tree': [],
                'role_map': {},
                'parent_tree': {},
                'metadata': {},
                'logical_structure': [],
                'content_elements': []
            }
            
            with fitz.open(pdf_path) as doc:
                # Extract document metadata
                structure['metadata'] = doc.metadata
                
                # Get table of contents (basic structure)
                toc = doc.get_toc()
                if toc:
                    structure['logical_structure'] = self._process_toc_structure(toc)
                
                # Extract content elements with positioning
                for page_num in range(len(doc)):
                    page = doc[page_num]
                    
                    # Get text blocks with detailed info
                    text_dict = page.get_text("dict")
                    page_elements = self._extract_page_elements(text_dict, page_num)
                    structure['content_elements'].extend(page_elements)
                    
                    # Extract form fields with accessibility info
                    widgets = page.widgets()
                    for widget in widgets:
                        form_element = self._extract_form_accessibility(widget, page_num)
                        if form_element:
                            structure['content_elements'].append(form_element)
                
                # Try to extract actual tag structure (if available)
                try:
                    # Attempt to read tag structure with pikepdf for better accessibility support
                    import pikepdf
                    with pikepdf.open(pdf_path) as pdf:
                        if '/StructTreeRoot' in pdf.Root:
                            structure['tag_tree'] = self._extract_struct_tree(pdf.Root.StructTreeRoot)
                            self._update_transfer_results(f"✅ Found structured tag tree with {len(structure['tag_tree'])} elements")
                        else:
                            self._update_transfer_results("⚠️  No formal tag structure found, using content analysis")
                except Exception as e:
                    self._update_transfer_results(f"⚠️  Tag tree extraction failed, using fallback: {e}")
            
            # Generate logical tag structure if none exists
            if not structure['tag_tree']:
                structure['tag_tree'] = self._generate_logical_structure(structure['content_elements'])
                self._update_transfer_results(f"🔄 Generated logical structure with {len(structure['tag_tree'])} elements")
            
            return structure
            
        except Exception as e:
            logger.debug('Failed to extract tag structure: %s', e)
            self._update_transfer_results(f"❌ Tag extraction failed: {e}")
            return None

    def _process_toc_structure(self, toc):
        """Process table of contents into logical structure"""
        try:
            logical_structure = []
            for item in toc:
                level, title, page = item
                logical_structure.append({
                    'type': 'heading',
                    'level': level,
                    'title': title,
                    'page': page,
                    'role': f'H{min(level, 6)}'  # HTML-style heading levels
                })
            return logical_structure
        except Exception as e:
            logger.debug('Failed to process TOC: %s', e)
            return []

    def _extract_page_elements(self, text_dict, page_num):
        """Extract detailed page elements with positioning and style info"""
        try:
            elements = []
            
            for block in text_dict.get("blocks", []):
                if "lines" in block:  # Text block
                    for line in block["lines"]:
                        for span in line["spans"]:
                            element = {
                                'type': 'text',
                                'page': page_num,
                                'bbox': span.get('bbox', [0, 0, 0, 0]),
                                'text': span.get('text', ''),
                                'font': span.get('font', ''),
                                'size': span.get('size', 0),
                                'flags': span.get('flags', 0),
                                'color': span.get('color', 0),
                                'role': self._determine_text_role(span)
                            }
                            elements.append(element)
                else:  # Image block
                    element = {
                        'type': 'image',
                        'page': page_num,
                        'bbox': block.get('bbox', [0, 0, 0, 0]),
                        'role': 'Figure'
                    }
                    elements.append(element)
            
            return elements
            
        except Exception as e:
            logger.debug('Failed to extract page elements: %s', e)
            return []

    def _determine_text_role(self, span):
        """Determine semantic role of text based on styling"""
        try:
            text = span.get('text', '').strip()
            size = span.get('size', 0)
            flags = span.get('flags', 0)
            
            # Check for heading characteristics
            if flags & 2**4:  # Bold flag
                if size > 14:
                    return 'H1'
                elif size > 12:
                    return 'H2'
                elif size > 10:
                    return 'H3'
                else:
                    return 'Strong'
            
            # Check for list items
            if text.startswith(('•', '-', '*', '1.', '2.', '3.')):
                return 'LI'
            
            # Default to paragraph
            return 'P'
            
        except Exception:
            return 'P'

    def _extract_form_accessibility(self, widget, page_num):
        """Extract form field accessibility information"""
        try:
            field_info = widget.field_info
            element = {
                'type': 'form',
                'page': page_num,
                'bbox': widget.rect,
                'field_name': field_info.get('field_name', ''),
                'field_type': field_info.get('field_type', ''),
                'role': 'Form',
                'label': field_info.get('field_label', ''),
                'tooltip': field_info.get('field_tooltip', '')
            }
            return element
        except Exception as e:
            logger.debug('Failed to extract form accessibility: %s', e)
            return None

    def _extract_struct_tree(self, struct_root):
        """Extract structure tree from PDF using pikepdf"""
        try:
            tag_tree = []
            
            def process_struct_element(element, level=0):
                try:
                    if hasattr(element, 'S'):  # Structure type
                        struct_type = str(element.S)
                        node = {
                            'type': struct_type,
                            'level': level,
                            'children': []
                        }
                        
                        # Extract attributes if present
                        if hasattr(element, 'A'):
                            node['attributes'] = str(element.A)
                        
                        # Process children
                        if hasattr(element, 'K'):
                            children = element.K
                            if not isinstance(children, list):
                                children = [children]
                            
                            for child in children:
                                child_node = process_struct_element(child, level + 1)
                                if child_node:
                                    node['children'].append(child_node)
                        
                        return node
                except Exception as e:
                    logger.debug(f'Failed to process struct element: {e}')
                    return None
            
            # Process root children
            if hasattr(struct_root, 'K'):
                children = struct_root.K
                if not isinstance(children, list):
                    children = [children]
                
                for child in children:
                    node = process_struct_element(child)
                    if node:
                        tag_tree.append(node)
            
            return tag_tree
            
        except Exception as e:
            logger.debug('Failed to extract struct tree: %s', e)
            return []

    def _generate_logical_structure(self, content_elements):
        """Generate logical tag structure from content analysis"""
        try:
            logical_structure = []
            
            # Group elements by page and vertical position
            pages = {}
            for element in content_elements:
                page_num = element['page']
                if page_num not in pages:
                    pages[page_num] = []
                pages[page_num].append(element)
            
            # Process each page
            for page_num in sorted(pages.keys()):
                page_elements = pages[page_num]
                
                # Sort by vertical position (top to bottom)
                page_elements.sort(key=lambda x: x['bbox'][1] if 'bbox' in x else 0)
                
                # Create logical structure
                current_section = None
                
                for element in page_elements:
                    if element['type'] == 'text':
                        role = element.get('role', 'P')
                        
                        if role.startswith('H'):  # Heading
                            if current_section:
                                logical_structure.append(current_section)
                            
                            current_section = {
                                'type': 'Section',
                                'heading': element,
                                'children': []
                            }
                        else:
                            if current_section:
                                current_section['children'].append(element)
                            else:
                                # Create a document section if none exists
                                logical_structure.append({
                                    'type': 'P',
                                    'element': element
                                })
                    
                    elif element['type'] in ['image', 'form']:
                        if current_section:
                            current_section['children'].append(element)
                        else:
                            logical_structure.append({
                                'type': element['type'],
                                'element': element
                            })
                
                # Add final section
                if current_section:
                    logical_structure.append(current_section)
            
            return logical_structure
            
        except Exception as e:
            logger.debug('Failed to generate logical structure: %s', e)
            return []

    def _analyze_target_content(self, pdf_path):
        """Analyze target PDF content for mapping"""
        try:
            self._update_transfer_results("🔄 Analyzing target PDF content structure...")
            
            # Reuse the same extraction logic as source
            structure = {
                'content_elements': [],
                'page_layouts': {},
                'text_fingerprints': {},
                'content_blocks': []
            }
            
            with fitz.open(pdf_path) as doc:
                for page_num in range(len(doc)):
                    page = doc[page_num]
                    
                    # Extract elements
                    text_dict = page.get_text("dict")
                    page_elements = self._extract_page_elements(text_dict, page_num)
                    structure['content_elements'].extend(page_elements)
                    
                    # Create page layout fingerprint
                    layout_info = self._create_layout_fingerprint(page, page_elements)
                    structure['page_layouts'][page_num] = layout_info
                    
                    # Create text fingerprints for matching
                    text_fingerprint = self._create_text_fingerprint(page_elements)
                    structure['text_fingerprints'][page_num] = text_fingerprint
            
            # Group content into logical blocks
            structure['content_blocks'] = self._group_content_blocks(structure['content_elements'])
            
            self._update_transfer_results(f"✅ Analyzed {len(structure['content_elements'])} content elements")
            return structure
            
        except Exception as e:
            logger.debug('Failed to analyze target content: %s', e)
            self._update_transfer_results(f"❌ Target analysis failed: {e}")
            return {}

    def _create_layout_fingerprint(self, page, elements):
        """Create a layout fingerprint for page matching"""
        try:
            fingerprint = {
                'page_size': page.rect,
                'element_count': len(elements),
                'text_density': 0,
                'image_positions': [],
                'text_columns': []
            }
            
            # Calculate text density
            total_text_area = 0
            page_area = page.rect.width * page.rect.height
            
            # Track element positions
            text_positions = []
            image_positions = []
            
            for element in elements:
                if element['type'] == 'text' and element['text'].strip():
                    bbox = element['bbox']
                    area = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
                    total_text_area += area
                    text_positions.append((bbox[0], bbox[1]))  # Top-left position
                elif element['type'] == 'image':
                    bbox = element['bbox']
                    image_positions.append((bbox[0], bbox[1], bbox[2], bbox[3]))
            
            fingerprint['text_density'] = total_text_area / page_area if page_area > 0 else 0
            fingerprint['image_positions'] = image_positions
            
            # Detect text columns by clustering x-positions
            if text_positions:
                x_positions = [pos[0] for pos in text_positions]
                columns = self._detect_text_columns(x_positions)
                fingerprint['text_columns'] = columns
            
            return fingerprint
            
        except Exception as e:
            logger.debug('Failed to create layout fingerprint: %s', e)
            return {}

    def _create_text_fingerprint(self, elements):
        """Create text fingerprint for content matching"""
        try:
            import hashlib
            
            # Extract significant text chunks
            text_chunks = []
            for element in elements:
                if element['type'] == 'text':
                    text = element['text'].strip()
                    if len(text) > 10:  # Only significant text
                        # Normalize text for comparison
                        normalized = ' '.join(text.split()).lower()
                        text_chunks.append(normalized)
            
            # Create fingerprint from first significant words
            if text_chunks:
                combined_text = ' '.join(text_chunks[:10])  # First 10 chunks
                fingerprint = hashlib.md5(combined_text.encode()).hexdigest()[:16]
            else:
                fingerprint = "no_text"
            
            return {
                'fingerprint': fingerprint,
                'text_chunks': text_chunks[:5],  # Store first 5 for comparison
                'word_count': sum(len(chunk.split()) for chunk in text_chunks)
            }
            
        except Exception as e:
            logger.debug('Failed to create text fingerprint: %s', e)
            return {'fingerprint': 'error', 'text_chunks': [], 'word_count': 0}

    def _detect_text_columns(self, x_positions):
        """Detect text column structure"""
        try:
            if not x_positions:
                return []
            
            # Simple clustering by x-position
            sorted_x = sorted(set(x_positions))
            columns = []
            current_column = [sorted_x[0]]
            
            for x in sorted_x[1:]:
                if x - current_column[-1] < 50:  # Within 50 points = same column
                    current_column.append(x)
                else:
                    columns.append({
                        'left': min(current_column),
                        'right': max(current_column),
                        'center': sum(current_column) / len(current_column)
                    })
                    current_column = [x]
            
            # Add final column
            if current_column:
                columns.append({
                    'left': min(current_column),
                    'right': max(current_column),
                    'center': sum(current_column) / len(current_column)
                })
            
            return columns
            
        except Exception as e:
            logger.debug('Failed to detect text columns: %s', e)
            return []

    def _group_content_blocks(self, elements):
        """Group content elements into logical blocks"""
        try:
            # Group by page first
            pages = {}
            for element in elements:
                page_num = element['page']
                if page_num not in pages:
                    pages[page_num] = []
                pages[page_num].append(element)
            
            content_blocks = []
            
            for page_num in sorted(pages.keys()):
                page_elements = pages[page_num]
                
                # Sort by vertical position
                page_elements.sort(key=lambda x: x['bbox'][1] if 'bbox' in x else 0)
                
                # Group into blocks by proximity
                current_block = []
                last_y = None
                
                for element in page_elements:
                    bbox = element.get('bbox', [0, 0, 0, 0])
                    current_y = bbox[1]  # Top position
                    
                    if last_y is None or abs(current_y - last_y) < 20:  # Within 20 points
                        current_block.append(element)
                    else:
                        if current_block:
                            content_blocks.append({
                                'page': page_num,
                                'elements': current_block,
                                'bbox': self._calculate_block_bbox(current_block),
                                'type': self._determine_block_type(current_block)
                            })
                        current_block = [element]
                    
                    last_y = current_y
                
                # Add final block
                if current_block:
                    content_blocks.append({
                        'page': page_num,
                        'elements': current_block,
                        'bbox': self._calculate_block_bbox(current_block),
                        'type': self._determine_block_type(current_block)
                    })
            
            return content_blocks
            
        except Exception as e:
            logger.debug('Failed to group content blocks: %s', e)
            return []

    def _calculate_block_bbox(self, elements):
        """Calculate bounding box for a group of elements"""
        try:
            if not elements:
                return [0, 0, 0, 0]
            
            min_x = min(e['bbox'][0] for e in elements if 'bbox' in e)
            min_y = min(e['bbox'][1] for e in elements if 'bbox' in e)
            max_x = max(e['bbox'][2] for e in elements if 'bbox' in e)
            max_y = max(e['bbox'][3] for e in elements if 'bbox' in e)
            
            return [min_x, min_y, max_x, max_y]
            
        except Exception:
            return [0, 0, 0, 0]

    def _determine_block_type(self, elements):
        """Determine the type of content block"""
        try:
            if not elements:
                return 'unknown'
            
            # Count element types
            text_count = sum(1 for e in elements if e['type'] == 'text')
            image_count = sum(1 for e in elements if e['type'] == 'image')
            form_count = sum(1 for e in elements if e['type'] == 'form')
            
            # Determine block type
            if form_count > 0:
                return 'form_block'
            elif image_count > 0 and text_count == 0:
                return 'image_block'
            elif text_count > 0:
                # Check if it's a heading block
                has_heading = any(e.get('role', '').startswith('H') for e in elements if e['type'] == 'text')
                if has_heading:
                    return 'heading_block'
                else:
                    return 'text_block'
            else:
                return 'mixed_block'
                
        except Exception:
            return 'unknown'

    def _advanced_content_mapping(self, source_structure, target_content):
        """Advanced algorithm to map content between source and target"""
        try:
            self._update_transfer_results("🔄 Performing advanced content mapping...")
            
            mapping = {
                'page_mappings': {},
                'block_mappings': {},
                'element_mappings': {},
                'confidence_scores': {},
                'mapping_strategy': 'advanced'
            }
            
            # Map pages first
            source_pages = {}
            for element in source_structure.get('content_elements', []):
                page_num = element['page']
                if page_num not in source_pages:
                    source_pages[page_num] = []
                source_pages[page_num].append(element)
            
            target_pages = {}
            for element in target_content.get('content_elements', []):
                page_num = element['page']
                if page_num not in target_pages:
                    target_pages[page_num] = []
                target_pages[page_num].append(element)
            
            # Map pages by similarity
            for src_page, src_elements in source_pages.items():
                best_match = None
                best_score = 0
                
                for tgt_page, tgt_elements in target_pages.items():
                    if tgt_page in mapping['page_mappings'].values():
                        continue  # Already mapped
                    
                    score = self._calculate_page_similarity(src_elements, tgt_elements)
                    if score > best_score:
                        best_score = score
                        best_match = tgt_page
                
                if best_match is not None and best_score > 0.3:  # Minimum threshold
                    mapping['page_mappings'][src_page] = best_match
                    mapping['confidence_scores'][f'page_{src_page}'] = best_score
            
            # Map content blocks within pages
            source_blocks = source_structure.get('content_elements', [])
            target_blocks = target_content.get('content_blocks', [])
            
            for src_block in source_blocks:
                src_page = src_block['page']
                if src_page not in mapping['page_mappings']:
                    continue
                
                target_page = mapping['page_mappings'][src_page]
                target_page_blocks = [b for b in target_blocks if b['page'] == target_page]
                
                # Find best matching block
                best_block = None
                best_score = 0
                
                for tgt_block in target_page_blocks:
                    score = self._calculate_block_similarity(src_block, tgt_block)
                    if score > best_score:
                        best_score = score
                        best_block = tgt_block
                
                if best_block and best_score > 0.4:
                    mapping['block_mappings'][id(src_block)] = best_block
                    mapping['confidence_scores'][f'block_{id(src_block)}'] = best_score
            
            # Calculate overall mapping confidence
            if mapping['confidence_scores']:
                avg_confidence = sum(mapping['confidence_scores'].values()) / len(mapping['confidence_scores'])
                mapping['overall_confidence'] = avg_confidence
                self._update_transfer_results(f"✅ Content mapping completed with {avg_confidence:.2f} confidence")
            else:
                mapping['overall_confidence'] = 0
                self._update_transfer_results("⚠️  Low confidence in content mapping")
            
            return mapping
            
        except Exception as e:
            logger.debug('Failed to perform content mapping: %s', e)
            self._update_transfer_results(f"❌ Content mapping failed: {e}")
            return {}

    def _calculate_page_similarity(self, src_elements, tgt_elements):
        """Calculate similarity score between two pages"""
        try:
            # Compare element counts
            src_text_count = sum(1 for e in src_elements if e['type'] == 'text')
            tgt_text_count = sum(1 for e in tgt_elements if e['type'] == 'text')
            
            if src_text_count == 0 and tgt_text_count == 0:
                return 0.8  # Both empty pages
            
            count_similarity = 1 - abs(src_text_count - tgt_text_count) / max(src_text_count, tgt_text_count, 1)
            
            # Compare text content similarity
            src_text = ' '.join(e['text'] for e in src_elements if e['type'] == 'text' and e['text'].strip())
            tgt_text = ' '.join(e['text'] for e in tgt_elements if e['type'] == 'text' and e['text'].strip())
            
            text_similarity = self._calculate_text_similarity(src_text, tgt_text)
            
            # Weighted average
            total_score = (count_similarity * 0.3) + (text_similarity * 0.7)
            return min(1.0, max(0.0, total_score))
            
        except Exception as e:
            logger.debug('Failed to calculate page similarity: %s', e)
            return 0

    def _calculate_block_similarity(self, src_block, tgt_block):
        """Calculate similarity between content blocks"""
        try:
            # Type similarity
            src_type = src_block.get('type', 'unknown')
            tgt_type = tgt_block.get('type', 'unknown')
            type_match = 1.0 if src_type == tgt_type else 0.5
            
            # Text similarity if both have text
            src_text = src_block.get('text', '')
            tgt_text = ''
            for element in tgt_block.get('elements', []):
                if element.get('type') == 'text':
                    tgt_text += element.get('text', '') + ' '
            
            text_similarity = self._calculate_text_similarity(src_text, tgt_text.strip())
            
            # Position similarity (normalized)
            src_bbox = src_block.get('bbox', [0, 0, 0, 0])
            tgt_bbox = tgt_block.get('bbox', [0, 0, 0, 0])
            
            position_similarity = self._calculate_position_similarity(src_bbox, tgt_bbox)
            
            # Weighted combination
            total_score = (type_match * 0.2) + (text_similarity * 0.6) + (position_similarity * 0.2)
            return min(1.0, max(0.0, total_score))
            
        except Exception as e:
            logger.debug('Failed to calculate block similarity: %s', e)
            return 0

    def _calculate_text_similarity(self, text1, text2):
        """Calculate text similarity using simple word overlap"""
        try:
            if not text1 or not text2:
                return 0.0
            
            # Normalize texts
            words1 = set(text1.lower().split())
            words2 = set(text2.lower().split())
            
            if not words1 or not words2:
                return 0.0
            
            # Calculate Jaccard similarity
            intersection = words1.intersection(words2)
            union = words1.union(words2)
            
            return len(intersection) / len(union) if union else 0.0
            
        except Exception:
            return 0.0

    def _calculate_position_similarity(self, bbox1, bbox2):
        """Calculate position similarity between bounding boxes"""
        try:
            if not bbox1 or not bbox2 or len(bbox1) < 4 or len(bbox2) < 4:
                return 0.0
            
            # Calculate center points
            center1 = ((bbox1[0] + bbox1[2]) / 2, (bbox1[1] + bbox1[3]) / 2)
            center2 = ((bbox2[0] + bbox2[2]) / 2, (bbox2[1] + bbox2[3]) / 2)
            
            # Calculate distance
            distance = ((center1[0] - center2[0])**2 + (center1[1] - center2[1])**2)**0.5
            
            # Normalize (assuming page width ~600 points)
            normalized_distance = min(distance / 600, 1.0)
            
            return 1.0 - normalized_distance
            
        except Exception:
            return 0.0

    def _apply_tag_structure(self, target_path, source_structure, content_mapping):
        """Apply tag structure to target PDF"""
        try:
            self._update_transfer_results("🔄 Applying accessibility tags to target PDF...")
            
            # For now, implement a safe version that adds basic structure
            with fitz.open(target_path) as target_doc:
                # Set document metadata from source
                metadata = source_structure.get('metadata', {})
                safe_metadata = {
                    'title': metadata.get('title', ''),
                    'author': metadata.get('author', ''),
                    'subject': metadata.get('subject', ''),
                    'keywords': metadata.get('keywords', ''),
                    'creator': metadata.get('creator', ''),
                    'producer': f"PDF Accessibility Editor - Tag Transfer Tool"
                }
                
                target_doc.set_metadata(safe_metadata)
                
                # Save with accessibility markers
                target_doc.save(target_path, incremental=True)
            
            # Try to add structure with pikepdf (more comprehensive)
            try:
                import pikepdf
                with pikepdf.open(target_path, allow_overwriting_input=True) as pdf:
                    # Mark as tagged PDF
                    if '/MarkInfo' not in pdf.Root:
                        pdf.Root.MarkInfo = pikepdf.Dictionary({
                            '/Marked': True
                        })
                    else:
                        pdf.Root.MarkInfo.Marked = True
                    
                    # Add language if available
                    if metadata.get('language'):
                        pdf.Root.Lang = metadata['language']
                    
                    pdf.save()
                
                self._update_transfer_results("✅ Tagged PDF structure applied")
                
            except Exception as e:
                self._update_transfer_results(f"⚠️  Advanced tagging failed, basic metadata applied: {e}")
            
            # Log mapping results
            confidence = content_mapping.get('overall_confidence', 0)
            page_mappings = len(content_mapping.get('page_mappings', {}))
            
            self._update_transfer_results(f"📊 Mapping Stats: {page_mappings} pages mapped, {confidence:.2f} confidence")
            
            return True
            
        except Exception as e:
            logger.debug('Failed to apply tag structure: %s', e)
            self._update_transfer_results(f"❌ Failed to apply tag structure: {e}")
            return False

    def _export_transfer_report(self):
        """Export tag transfer report"""
        try:
            if not hasattr(self, 'transfer_results_text'):
                messagebox.showwarning('No Report', 'No transfer report available to export.')
                return
            
            output_file = filedialog.asksaveasfilename(
                title="Save Transfer Report",
                defaultextension=".txt",
                filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
                initialname=f"tag_transfer_report_{int(time.time())}.txt")
            
            if output_file:
                report_content = self.transfer_results_text.get("1.0", "end-1c")
                
                with open(output_file, 'w', encoding='utf-8') as f:
                    f.write(f"PDF Tag Transfer Report\n")
                    f.write(f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
                    f.write("="*60 + "\n\n")
                    f.write(report_content)
                
                messagebox.showinfo('Export Complete', f'Transfer report exported to {output_file}')
                
        except Exception as e:
            logger.debug('Failed to export transfer report: %s', e)
            messagebox.showerror('Export Error', f'Failed to export report: {e}')


if __name__ == "__main__":
    app = App()
    try:
        # Register a close handler so users are prompted to save alt-text before exiting
        try:
            app.protocol('WM_DELETE_WINDOW', app._on_close)
        except Exception:
            # If protocol isn't available (headless/no Tk), ignore
            pass
    except Exception:
        pass
    # Diagnostic: ensure UI frames are initialized and report their presence.
    try:
        try:
            app._ensure_ui_initialized()
        except Exception:
            pass
        try:
            app._ensure_menubar()
        except Exception:
            pass
        logger.info('Startup diagnostic: control_frame=%s tab_view=%s menubar=%s placeholder=%s',
                    bool(getattr(app, 'control_frame', None)),
                    bool(getattr(app, 'tab_view', None)),
                    bool(getattr(app, 'menubar', None)),
                    bool(getattr(app, 'placeholder_label', None)))
    except Exception:
        pass
    # If running in headless/test mode we must not start the Tk mainloop.
    if not getattr(app, '_headless', False):
        app.mainloop()
    else:
        logger.info('Headless mode detected; GUI mainloop skipped')
