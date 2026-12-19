"""opencode-style full-screen model picker: presets, Fetch, live search, list,
manual entry, Save/Cancel. Tab/S-Tab focus, Ctrl-F fetch, Enter pick, Esc cancel."""
import sys
import threading

from uproot.llm.providers import PROVIDER_PRESETS, fetch_models, FetchError


class _State:
    def __init__(self):
        self.models = []
        self.provider = "custom"
        self.preset_key = ""
        self.want_model = None
        self.status = "pick a provider, then Fetch"
        self.fetching = False


def pick_model(cfg):
    if not sys.stdout.isatty():
        return _pick_text(cfg)
    try:
        return _pick_tui(cfg)
    except Exception as e:
        print(f"[picker] TUI failed ({type(e).__name__}: {e}) - using text mode")
        return _pick_text(cfg)


def _pick_tui(cfg, input=None, output=None):
    from prompt_toolkit.application import Application
    from prompt_toolkit.key_binding import KeyBindings
    from prompt_toolkit.layout import Layout, HSplit, VSplit
    from prompt_toolkit.layout.controls import FormattedTextControl
    from prompt_toolkit.layout.dimension import D
    from prompt_toolkit.layout.containers import Window
    from prompt_toolkit.widgets import Button, Frame, Label, TextArea, RadioList
    from prompt_toolkit.filters import has_focus
    from prompt_toolkit.styles import Style

    st = _State()
    base_area = TextArea(height=1, multiline=False, prompt="")
    key_area = TextArea(height=1, multiline=False, password=True)
    search_area = TextArea(height=1, multiline=False)
    manual_area = TextArea(height=1, multiline=False)
    radio = RadioList([("", "(no models yet - press Fetch)")])

    def _radio_value():
        if not radio.values:
            return ""
        i = min(radio._selected_index, len(radio.values) - 1)
        return radio.values[i][0]

    def set_models(models, keep_selection=True):
        prev = _radio_value() if keep_selection else None
        st.models = models
        flt = search_area.text.strip().lower()
        shown = [m for m in models if flt in m.lower()] if flt else list(models)
        radio.values = [(m, m) for m in shown] or [("", "(no match - clear search or type manually)")]
        radio._selected_index = 0
        if st.want_model and st.want_model in shown:
            radio._selected_index = shown.index(st.want_model)
        elif prev in shown:
            radio._selected_index = shown.index(prev)
        radio.current_value = radio.values[radio._selected_index][0]
        st.status = f"{len(models)} models fetched, {len(shown)} shown"
        app.invalidate()

    def do_fetch(_=None):
        if st.fetching:
            return
        url = base_area.text.strip()
        key = key_area.text.strip() or st.preset_key
        if not url:
            st.status = "enter a base URL first"
            app.invalidate()
            return
        st.fetching = True
        hint = key if key.startswith("$") else ("set" if key else "none")
        st.status = f"fetching {url}/models (key: {hint}) ..."
        app.invalidate()

        def worker():
            try:
                models = fetch_models(url, key)
                st.fetching = False
                set_models(models)
            except FetchError as e:
                st.fetching = False
                st.status = f"fetch failed: {e} - type model id in Manual field"
                app.invalidate()
            except Exception as e:
                st.fetching = False
                st.status = f"fetch error: {type(e).__name__}: {e}"
                app.invalidate()

        threading.Thread(target=worker, daemon=True).start()

    def do_save(_=None):
        model = manual_area.text.strip()
        if not model:
            val = _radio_value()
            model = val if val else ""
        if not model:
            st.status = "select a model from the list or type one in Manual"
            app.invalidate()
            return
        if not base_area.text.strip():
            st.status = "base URL is empty"
            app.invalidate()
            return
        app.exit(result={"provider": st.provider,
                         "base_url": base_area.text.strip(),
                         "api_key": key_area.text.strip() or st.preset_key,
                         "model": model,
                         "models_cache": st.models})

    def do_cancel(_=None):
        app.exit(result=None)

    def provider_handler(name, url, key, want=None):
        def h():
            st.provider = name
            st.want_model = want
            st.preset_key = key
            base_area.text = url
            key_area.text = ""
            manual_area.text = ""
            app.layout.focus(key_area)   # click provider -> type key, no Tab
            if url:
                do_fetch()
            else:
                st.status = "custom endpoint: enter base URL + key, then Fetch"
                app.invalidate()
        return h

    prov_buttons = []
    for name, url, key in PROVIDER_PRESETS:
        prov_buttons.append(Button(f"  {name}", handler=provider_handler(name, url, key), width=24))
    for name, prof in cfg.models.items():
        prov_buttons.append(Button(f"* {name}"[:24],
                                   handler=provider_handler(name, prof.get("base_url", ""),
                                                            prof.get("api_key", ""),
                                                            prof.get("model")), width=24))

    fetch_btn = Button("Fetch models", handler=do_fetch, width=16)
    save_btn = Button("Save profile", handler=do_save, width=16)
    cancel_btn = Button("Cancel", handler=do_cancel, width=10)
    status_win = Window(FormattedTextControl(lambda: st.status), height=1,
                        dont_extend_height=True, style="class:status")

    def row(label, widget, lw=10):
        return VSplit([Label(label, width=lw), widget], padding=1)

    right = HSplit([
        row("Base URL", base_area),
        row("API key", key_area),
        VSplit([fetch_btn, Label("  "), status_win], padding=1),
        row("Search", search_area),
        Frame(radio, title="Models (Up/Down, Enter picks)", height=D(min=6, weight=1)),
        row("Manual", manual_area),
        VSplit([save_btn, Label("  "), cancel_btn], padding=1),
    ], padding=1)

    root = HSplit([
        Window(FormattedTextControl(
            " UpRoot - model picker | Made By Aryan Giri | giriaryan694-a11y "),
            height=1, style="class:title", dont_extend_height=True),
        VSplit([
            Frame(HSplit(prov_buttons, padding=0), title="Providers", width=28),
            Frame(right, title="Endpoint"),
        ]),
        Window(FormattedTextControl(
            " Tab/S-Tab: move | Ctrl-F: fetch | Search: filter | Enter: pick | Ctrl-S: save | Esc: cancel "),
            height=1, style="class:hint", dont_extend_height=True),
    ])

    kb = KeyBindings()

    @kb.add("tab")
    def _(event):
        event.app.layout.focus_next()

    @kb.add("s-tab")
    def _(event):
        event.app.layout.focus_previous()

    @kb.add("escape")
    def _(event):
        do_cancel()

    @kb.add("c-c")
    def _(event):
        do_cancel()

    @kb.add("c-f")
    def _(event):
        do_fetch()

    @kb.add("c-s")
    def _(event):
        do_save()

    @kb.add("enter", filter=has_focus(radio), eager=True)
    def _(event):
        do_save()

    def _accept_fetch(buf):
        do_fetch()
        return True

    def _accept_save(buf):
        do_save()
        return True

    def _accept_search(buf):
        app.layout.focus(radio)
        return True

    search_area.buffer.on_text_changed += lambda buf: set_models(st.models)
    base_area.accept_handler = _accept_fetch
    key_area.accept_handler = _accept_fetch
    manual_area.accept_handler = _accept_save
    search_area.accept_handler = _accept_search

    style = Style.from_dict({
        "title": "bg:#005f00 #ffffff bold",
        "hint": "bg:#222222 #aaaaaa",
        "status": "#00afff",
        "frame.border": "#5f8700",
        "frame.label": "#afff00 bold",
        "button": "bg:#333333 #ffffff",
        "button.focused": "bg:#005f00 #ffffff bold",
        "radio-selected": "bg:#005f00 #ffffff",
        "radio-list": "",
    })

    app = Application(layout=Layout(root, focused_element=base_area),
                      key_bindings=kb, full_screen=True, mouse_support=True,
                      style=style, input=input, output=output)
    return app.run()


def _pick_text(cfg):
    from prompt_toolkit import PromptSession
    ps = PromptSession()
    print("Providers:")
    entries = list(PROVIDER_PRESETS) + [
        (n, p.get("base_url", ""), p.get("api_key", "")) for n, p in cfg.models.items()]
    for i, (n, u, k) in enumerate(entries, 1):
        print(f"  {i:2}. {n:12} {u}")
    sel = ps.prompt("provider number or name [custom]: ").strip() or "custom"
    name, url, key = "custom", "", ""
    if sel.isdigit() and 1 <= int(sel) <= len(entries):
        name, url, key = entries[int(sel) - 1]
    else:
        for n, u, k in entries:
            if n == sel:
                name, url, key = n, u, k
                break
    url = ps.prompt(f"Base URL [{url}]: ").strip() or url
    key = ps.prompt(f"API key [{key}]: ", is_password=True).strip() or key
    models = []
    try:
        models = fetch_models(url, key)
        print(f"{len(models)} models:")
        for i, m in enumerate(models[:60], 1):
            print(f"  {i:3}. {m}")
    except FetchError as e:
        print(f"fetch failed: {e}")
    choice = ps.prompt("model number, id, or search substring: ").strip()
    model = ""
    if choice.isdigit() and models and 1 <= int(choice) <= min(len(models), 60):
        model = models[int(choice) - 1]
    elif choice in models:
        model = choice
    elif choice and models:
        hits = [m for m in models if choice.lower() in m.lower()]
        if len(hits) == 1:
            model = hits[0]
        elif hits:
            for i, m in enumerate(hits[:30], 1):
                print(f"  {i:3}. {m}")
            n = ps.prompt("number: ").strip()
            if n.isdigit() and 1 <= int(n) <= min(len(hits), 30):
                model = hits[int(n) - 1]
        else:
            model = choice
    else:
        model = choice
    if not model or not url:
        return None
    return {"provider": name, "base_url": url, "api_key": key, "model": model}
