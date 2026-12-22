import asyncio
import base64
import json
import os
import platform
import random
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
from patchright.async_api import async_playwright

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SELECTORS_PATH = os.path.join(BASE_DIR, "selectors.json")
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
DIAGNOSTICS_DIR = os.path.join(BASE_DIR, "diagnostics")

# ==========================================
# PERFIL ISOLADO MULTIPLATAFORMA E PORTA CDP
# ==========================================
CHROME_PORT = int(os.environ.get("FLOW_CHROME_PORT", "9333"))


def obter_diretorio_perfil() -> str:
    env_dir = os.environ.get("FLOW_PROFILE_DIR")
    if env_dir:
        return env_dir
    # Preserva C:\flow-mcp-profile se ja existir no Windows, senao usa ~/.flow-studio-profile
    if os.name == "nt" and os.path.exists(r"C:\flow-mcp-profile"):
        return r"C:\flow-mcp-profile"
    return os.path.join(os.path.expanduser("~"), ".flow-studio-profile")


CHROME_PROFILE_DIR = obter_diretorio_perfil()
LOGIN_MARKER_FILE = os.path.join(CHROME_PROFILE_DIR, ".login_completed")


def ja_fez_login_inicial() -> bool:
    return os.path.exists(LOGIN_MARKER_FILE)


def marcar_login_concluido():
    os.makedirs(CHROME_PROFILE_DIR, exist_ok=True)
    with open(LOGIN_MARKER_FILE, "w", encoding="utf-8") as f:
        f.write(datetime.now().isoformat())


def detectar_executavel_chrome() -> str:
    """Detecta o executavel do Google Chrome em qualquer computador (Windows, macOS ou Linux)."""
    env_chrome = os.environ.get("FLOW_CHROME_EXE")
    if env_chrome and os.path.exists(env_chrome):
        return env_chrome

    sistema = platform.system().lower()
    candidatos = []
    if sistema == "windows":
        local_app = os.environ.get("LOCALAPPDATA", "")
        prog_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        prog_x86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        candidatos = [
            os.path.join(prog_files, r"Google\Chrome\Application\chrome.exe"),
            os.path.join(prog_x86, r"Google\Chrome\Application\chrome.exe"),
            os.path.join(local_app, r"Google\Chrome\Application\chrome.exe"),
            os.path.join(prog_files, r"Google\Chrome Beta\Application\chrome.exe"),
        ]
    elif sistema == "darwin":
        candidatos = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            os.path.expanduser("~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            "/Applications/Google Chrome Beta.app/Contents/MacOS/Google Chrome Beta",
        ]
    else:
        for cmd in ("google-chrome", "google-chrome-stable", "chromium-browser", "chromium"):
            achado = shutil.which(cmd)
            if achado:
                candidatos.append(achado)

    for c in candidatos:
        if c and os.path.exists(c):
            return c
    raise FileNotFoundError(
        "Google Chrome nao encontrado automaticamente. Defina a variavel de ambiente FLOW_CHROME_EXE."
    )


# ==========================================
# HOT-RELOAD DE SELETORES E RPCs (AUTO-HEALING)
# ==========================================
DEFAULT_SELECTORS = {
    "rpc_ids": {
        "video_generate": ["YhhmEf", "eb1hJf", "Z9cAtf", "iFxMud"],
        "image_generate": ["Z9cAtf", "ogiZ0b", "iFxMud"],
        "status_poll": "jwpduf",
    },
    "selectors": {
        "projects_tab": 'button:has-text("Projects"), button:has-text("Projetos"), [role="tab"]:has-text("Projects"), [role="tab"]:has-text("Projetos")',
        "new_project_btn": 'button:has-text("New project"), button:has-text("Novo projeto"), a:has-text("New project"), a:has-text("Novo projeto")',
        "agent_panel_close": 'flow-agent-panel button[aria-label="Close"], flow-agent-panel button[aria-label="Fechar"], flow-agent-panel button:has-text("right_panel_close")',
        "agent_mode_switch": 'flow-agent-mode-switch button, button[aria-label="Flow Agent"]',
        "credit_banner_dismiss": 'flow-credit-banner button[aria-label="Dismiss credit banner"], flow-credit-banner button[aria-label*="Dismiss" i], flow-credit-banner button[aria-label*="Fechar" i], flow-credit-banner button:has-text("close")',
        "prompt_editor": ".ProseMirror:visible",
        "clear_prompt_btn": 'button[aria-label="Clear prompt"], button[aria-label="Limpar prompt"]',
        "image_ingredient_chip": 'button[aria-label="Image ingredient"]',
        "settings_trigger": '[aria-label="Settings trigger"]:visible, button.settings-trigger-button:visible, [aria-label*="Configura"]:visible, button:has-text("crop_"):visible',
        "tab_image": '.cdk-overlay-container button:has-text("Image"), .cdk-overlay-container button:has-text("Imagem")',
        "tab_video": '.cdk-overlay-container button:has-text("Video"), .cdk-overlay-container button:has-text("Vídeo")',
        "submode_frames": '.cdk-overlay-container button:has-text("Frames"), .cdk-overlay-container button:has-text("Quadros")',
        "submode_ingredients": '.cdk-overlay-container button:has-text("Ingredients"), .cdk-overlay-container button:has-text("Ingredientes")',
        "aspect_ratio_dropdown": '.cdk-overlay-container button.aspect-ratio-menu-trigger, .cdk-overlay-container button[aria-label^="Aspect ratio"], .cdk-overlay-container button[aria-label*="Propor"]',
        "model_dropdown": '.cdk-overlay-container button[aria-label="Select model family"], .cdk-overlay-container button[aria-label*="model" i], .cdk-overlay-container button:has-text("arrow_drop_down"):not(.aspect-ratio-menu-trigger)',
        "model_options": '.cdk-overlay-container [role="menuitem"], .cdk-overlay-container button',
        "slot_start_frame": 'button:text-is("Start"):visible, button:text-is("Início"):visible',
        "slot_end_frame": 'button:text-is("End"):visible, button:text-is("Fim"):visible',
        "swap_frames_btn": 'button[aria-label="Swap first and last frames"]',
        "slot_ingredients": '[aria-label="Add ingredients to the prompt box"]:visible',
        "upload_media_btn": '.cdk-overlay-container button:has-text("Upload media"), .cdk-overlay-container button:has-text("Upload"), .cdk-overlay-container [role="menuitem"]:has-text("Upload")',
        "start_generation_btn": '[aria-label="Start generation"]:visible, [aria-label="Iniciar geração"]:visible, button:has(mat-icon:text("arrow_forward")):visible',
        "image_tile_img": 'flow-image-tile img, img[src*="flow-content.google/image/"], img[src*="lh3.googleusercontent.com/asb/"], img[src*="flow.google.com/asb/"]',
        "video_tile": "flow-video-tile",
    },
    "video_models": {
        "lower_priority": "Veo 3.1 - Lite [Lower Priority]",
        "low_priority": "Veo 3.1 - Lite [Lower Priority]",
        "lite_low": "Veo 3.1 - Lite [Lower Priority]",
        "veo_3_1_t2v_lite_low_priority": "Veo 3.1 - Lite [Lower Priority]",
        "lite": "Veo 3.1 - Lite",
        "veo_lite": "Veo 3.1 - Lite",
        "fast": "Veo 3.1 - Fast",
        "veo_fast": "Veo 3.1 - Fast",
        "quality": "Veo 3.1 - Quality",
        "veo_quality": "Veo 3.1 - Quality",
        "omni": "Omni 1.2 Flash",
        "flash": "Omni 1.2 Flash",
        "omni_1.2": "Omni 1.2 Flash",
        "omni_1.1": "Omni 1.1 Flash",
        "abra_t2v_8s": "Omni 1.2 Flash",
    },
    "image_models": {
        "3": "Nano Banana 3",
        "3.0": "Nano Banana 3",
        "nano_3": "Nano Banana 3",
        "2.1": "Nano Banana 2.1",
        "nano_2.1": "Nano Banana 2.1",
        "pro": "Nano Banana Pro",
        "nano_pro": "Nano Banana Pro",
        "lite": "Nano Banana 2 Lite",
        "nano_lite": "Nano Banana 2 Lite",
    },
}


def carregar_seletores() -> dict:
    """Recarrega selectors.json em tempo real para permitir Auto-Healing sem reiniciar processos."""
    dados = json.loads(json.dumps(DEFAULT_SELECTORS))
    if os.path.exists(SELECTORS_PATH):
        try:
            with open(SELECTORS_PATH, "r", encoding="utf-8") as f:
                custom = json.load(f)
                for k, v in custom.items():
                    if isinstance(v, dict) and k in dados:
                        dados[k].update(v)
                    else:
                        dados[k] = v
        except Exception as e:
            print(f"[!] Aviso ao ler selectors.json: {e}")
    return dados


def atualizar_seletores(novos_dados: dict) -> dict:
    atual = carregar_seletores()
    for k, v in novos_dados.items():
        if isinstance(v, dict) and k in atual and isinstance(atual[k], dict):
            atual[k].update(v)
        else:
            atual[k] = v
    with open(SELECTORS_PATH, "w", encoding="utf-8") as f:
        json.dump(atual, f, indent=2, ensure_ascii=False)
    return atual


def carregar_config() -> dict:
    padrao = {
        "processos_simultaneos": 1,
        "espera_minima": 5,
        "espera_maxima": 14,
        "modo_invisivel": True,
        "modo_janela": "virtual_desktop",
        "criar_novo_projeto": True,
        "modo": "auto",
        "submodo_video": "auto",
        "modelo_video": "Veo 3.1 - Lite [Lower Priority]",
        "modelo_imagem": "Nano Banana 2.1",
        "proporcao": "16:9",
        "duracao": "8s",
        "resolucao": "720p",
        "quantidade": "x1",
        "imagem_in": "",
        "imagem_out": "",
        "ingredientes": [],
    }
    for p in ("config.json", CONFIG_PATH):
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    padrao.update(json.load(f))
                break
            except Exception:
                pass
    return padrao


def resolver_nome_modelo(nome, tipo):
    sels = carregar_seletores()
    if not nome:
        return "Veo 3.1 - Lite [Lower Priority]" if tipo == "video" else "Nano Banana 2.1"
    chave = nome.strip().lower()
    mapa = sels["video_models"] if tipo == "video" else sels["image_models"]
    return mapa.get(chave, nome.strip())


def resolver_caminho_midia(caminho):
    if not caminho:
        return None
    caminho = caminho.strip().strip('"').strip("'")
    if os.path.exists(caminho):
        return os.path.abspath(caminho)
    for pasta in (
        "imagens_geradas",
        "videos_gerados",
        os.path.join(BASE_DIR, "imagens_geradas"),
        os.path.join(BASE_DIR, "videos_gerados"),
    ):
        cand = os.path.join(pasta, caminho)
        if os.path.exists(cand):
            return os.path.abspath(cand)
    return os.path.abspath(caminho)


# ==========================================
# DIAGNOSTICO AUTO-HEALING PARA AGENTES DE IA
# ==========================================
async def coletar_diagnostico_pagina(page, motivo="", recent_rpcs=None, take_screenshot=True) -> dict:
    """
    Coleta um snapshot completo da pagina do Flow (DOM interativo, botoes, aria-labels,
    elementos customizados <flow-*>, estado do WIZ_global_data e screenshot) para que
    qualquer Agente de IA (Antigravity, Claude Code, GPT/Codex, Cursor) consiga diagnosticar
    e corrigir seletores ou RPCs quebrados automaticamente (Auto-Healing).
    """
    os.makedirs(DIAGNOSTICS_DIR, exist_ok=True)
    screenshot_path = os.path.join(DIAGNOSTICS_DIR, "last_diagnostic_screenshot.png")
    report_path = os.path.join(DIAGNOSTICS_DIR, "last_diagnostic_report.json")

    diag = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "reason": motivo,
        "selectors_file": SELECTORS_PATH,
        "flowapi_file": os.path.abspath(__file__),
        "current_selectors": carregar_seletores(),
        "recent_network_rpcs": recent_rpcs or [],
        "page_url": None,
        "params": {},
        "dom_snapshot": {},
        "screenshot_path": None,
        "auto_healing_instructions": (
            "Se um seletor CSS/Playwright ou RPC ID mudou no Google Flow: "
            "1) Analise `dom_snapshot.buttons`, `dom_snapshot.aria_elements`, `dom_snapshot.custom_flow_tags` e `recent_network_rpcs`. "
            "2) Veja a imagem em `screenshot_path` se precisar inspecionar visualmente a UI. "
            "3) Atualize `selectors.json` usando a ferramenta MCP `flow_update_selectors` (ou editando `selectors.json` / `flowapi.py`). "
            "4) Reexecute a tarefa imediatamente."
        ),
    }

    if not page or page.is_closed():
        diag["error"] = "Page is closed or unavailable"
        return diag

    try:
        diag["page_url"] = page.url
        diag["params"] = await obter_parametros_pagina(page)
        diag["dom_snapshot"] = await page.evaluate("""() => {
            const buttons = Array.from(document.querySelectorAll('button, [role="button"], [role="menuitem"], [role="tab"]'))
                .map(el => ({
                    tag: el.tagName.toLowerCase(),
                    text: (el.innerText || '').trim().slice(0, 80),
                    ariaLabel: el.getAttribute('aria-label') || '',
                    classes: (el.className || '').toString().slice(0, 80),
                    visible: el.offsetParent !== null
                }))
                .filter(b => b.visible && (b.text || b.ariaLabel));

            const editors = Array.from(document.querySelectorAll('[contenteditable="true"], textarea, input'))
                .map(el => ({
                    tag: el.tagName.toLowerCase(),
                    classes: (el.className || '').toString(),
                    placeholder: el.getAttribute('placeholder') || el.getAttribute('aria-label') || ''
                }));

            const customTags = Array.from(new Set(
                Array.from(document.querySelectorAll('*'))
                    .map(el => el.tagName.toLowerCase())
                    .filter(t => t.includes('flow-') || t.includes('sandbox-') || t.includes('video') || t.includes('image'))
            ));

            const overlayText = document.querySelector('.cdk-overlay-container')?.innerText || '';
            const bodyAlertText = Array.from(document.querySelectorAll('[role="alert"], .mat-mdc-snack-bar-label, snack-bar-container'))
                .map(e => (e.innerText || '').trim())
                .filter(Boolean);

            return {
                title: document.title,
                buttons: buttons.slice(0, 120),
                editors: editors,
                custom_flow_tags: customTags,
                overlay_text: overlayText.slice(0, 1000),
                alerts_or_toasts: bodyAlertText
            };
        }""")
        if take_screenshot:
            await page.screenshot(path=screenshot_path, full_page=False)
            diag["screenshot_path"] = screenshot_path
    except Exception as e:
        diag["collect_error"] = str(e)

    try:
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(diag, f, indent=2, ensure_ascii=False)
        diag["report_path"] = report_path
    except Exception:
        pass

    return diag


# ==========================================
# CONTROLE DO NAVEGADOR CHROME E JANELA EM AREA VALIDA
# ==========================================
WINDOW_VALID_LEFT = 100
WINDOW_VALID_TOP = 80
WINDOW_WIDTH = 1280
WINDOW_HEIGHT = 800


def iniciar_chrome_flow(invisivel=True, porta=CHROME_PORT, profile_dir=CHROME_PROFILE_DIR):
    """Inicia o Google Chrome padrao em perfil isolado sempre em coordenada valida (X=100, Y=80)."""
    chrome_exe = detectar_executavel_chrome()
    os.makedirs(profile_dir, exist_ok=True)
    pos_arg = f"--window-position={WINDOW_VALID_LEFT},{WINDOW_VALID_TOP}"
    args_list = [
        f"--remote-debugging-port={porta}",
        f'--user-data-dir="{profile_dir}"' if os.name == "nt" else f"--user-data-dir={profile_dir}",
        f"--window-size={WINDOW_WIDTH},{WINDOW_HEIGHT}",
        pos_arg,
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-timer-throttling",
        "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding",
        '"https://flow.google.com/"' if os.name == "nt" else "https://flow.google.com/",
    ]
    modo_txt = "SEGUNDO PLANO (AREA VALIDA 100,80)" if invisivel else "VISIVEL EM FOCO (100,80)"
    print(f"[*] Abrindo Google Chrome ({modo_txt}) na porta {porta}...")
    if os.name == "nt":
        cmd_str = f'"{chrome_exe}" ' + " ".join(args_list)
        ps_cmd = (
            f"Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
            f"-Arguments @{{CommandLine='{cmd_str}'}} | Out-Null"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if invisivel:
            modo = (carregar_config().get("modo_janela") or "virtual_desktop").strip().lower()
            for _ in range(12):
                if _encontrar_hwnds_chrome(porta):
                    enviar_janela_chrome_segundo_plano_windows(
                        porta,
                        usar_virtual_desktop=(modo == "virtual_desktop"),
                    )
                    controlar_visibilidade_taskbar(visivel=False, porta=porta)
                    break
                time.sleep(0.25)
    else:
        subprocess.Popen(
            [chrome_exe] + args_list,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


def _encontrar_hwnds_chrome(porta: int = CHROME_PORT) -> list[int]:
    """Retorna os HWNDs principais (Chrome_WidgetWin_1) do Chrome ligado na porta CDP informada."""
    if platform.system() != "Windows":
        return []
    try:
        import ctypes
        from ctypes import wintypes
        import psutil

        user32 = ctypes.windll.user32
        target_pids = set()
        for p in psutil.process_iter(["pid", "name", "cmdline"]):
            if p.info["name"] == "chrome.exe":
                cmd = " ".join(p.info["cmdline"] or [])
                if f"--remote-debugging-port={porta}" in cmd:
                    target_pids.add(p.info["pid"])
        if not target_pids:
            return []

        hwnds = []

        def cb(hwnd, lparam):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value in target_pids:
                cls_name = ctypes.create_unicode_buffer(256)
                user32.GetClassNameW(hwnd, cls_name, 256)
                if "Chrome_WidgetWin_1" in cls_name.value:
                    hwnds.append(int(hwnd))
            return 1

        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(WNDENUMPROC(cb), 0)
        return hwnds
    except Exception:
        return []


def focar_janela_chrome_windows(porta: int = CHROME_PORT) -> bool:
    """Garante que a janela do Chrome esteja restaurada e trazida para foco no Windows."""
    if platform.system() != "Windows":
        return False
    hwnds = _encontrar_hwnds_chrome(porta)
    if not hwnds:
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        SW_SHOW = 5
        SW_RESTORE = 9
        HWND_TOP = 0
        SWP_NOSIZE = 0x0001
        SWP_NOMOVE = 0x0002
        SWP_SHOWWINDOW = 0x0040

        fg_hwnd = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
        cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()

        for hwnd in hwnds:
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, SW_RESTORE)
            else:
                user32.ShowWindow(hwnd, SW_SHOW)
            user32.SetWindowPos(hwnd, HWND_TOP, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
            if fg_tid and fg_tid != cur_tid:
                user32.AttachThreadInput(fg_tid, cur_tid, True)
            try:
                user32.SetForegroundWindow(hwnd)
            finally:
                if fg_tid and fg_tid != cur_tid:
                    user32.AttachThreadInput(fg_tid, cur_tid, False)
        return True
    except Exception:
        return False


def enviar_janela_chrome_segundo_plano_windows(porta: int = CHROME_PORT, usar_virtual_desktop: bool = False) -> bool:
    """Envia a janela do Chrome para segundo plano sem minimizar e sem usar coordenadas negativas."""
    if platform.system() != "Windows":
        return False
    hwnds = _encontrar_hwnds_chrome(porta)
    if not hwnds:
        return False

    if usar_virtual_desktop:
        try:
            from pyvda import AppView, VirtualDesktop, get_virtual_desktops

            if len(get_virtual_desktops()) < 2:
                VirtualDesktop.create()
            destino = VirtualDesktop(2)
            for hwnd in hwnds:
                av = AppView(hwnd)
                if not av.is_on_desktop(destino):
                    av.move(destino)
            print("[*] Janela Chrome mantida em Virtual Desktop #2 (area valida 100,80).")
            return True
        except Exception as e:
            print(f"[!] Virtual Desktop indisponivel ({e}); usando fallback valid_background (HWND_BOTTOM).")

    try:
        import ctypes

        user32 = ctypes.windll.user32
        HWND_BOTTOM = 1
        SWP_NOSIZE = 0x0001
        SWP_NOMOVE = 0x0002
        SWP_NOACTIVATE = 0x0010
        for hwnd in hwnds:
            user32.SetWindowPos(hwnd, HWND_BOTTOM, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        print("[*] Janela Chrome mantida em valid_background (HWND_BOTTOM em 100,80).")
        return True
    except Exception:
        return False


def controlar_visibilidade_taskbar(visivel: bool, porta: int = CHROME_PORT):
    """
    No Windows, oculta ou exibe o icone da janela do Chrome na barra de tarefas (Taskbar)
    usando a interface COM nativa ITaskbarList (DeleteTab / AddTab), mantendo a janela em area valida.
    """
    if platform.system() != "Windows":
        return False
    hwnds = _encontrar_hwnds_chrome(porta)
    if not hwnds:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        ole32 = ctypes.windll.ole32

        h_default = user32.OpenDesktopW("Default", 0, False, 0x10000000)
        if h_default:
            user32.SetThreadDesktop(h_default)

        ole32.CoInitialize(None)

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_byte * 8),
            ]

        CLSID_TaskbarList = GUID(
            0x56FDF344,
            0xFD6D,
            0x11D0,
            (ctypes.c_byte * 8)(0x95, 0x8A, 0x00, 0x60, 0x97, 0xC9, 0xA0, 0x90),
        )
        IID_ITaskbarList = GUID(
            0x56FDF342,
            0xFD6D,
            0x11D0,
            (ctypes.c_byte * 8)(0x95, 0x8A, 0x00, 0x60, 0x97, 0xC9, 0xA0, 0x90),
        )

        p_tbl = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(
            ctypes.byref(CLSID_TaskbarList),
            None,
            1,
            ctypes.byref(IID_ITaskbarList),
            ctypes.byref(p_tbl),
        )
        if hr != 0 or not p_tbl.value:
            return False

        vtable = ctypes.cast(p_tbl, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        hr_init = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtable[3])
        hr_init(p_tbl)

        add_tab = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.HWND)(vtable[4])
        del_tab = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.HWND)(vtable[5])

        for hwnd in hwnds:
            if visivel:
                add_tab(p_tbl, hwnd)
            else:
                del_tab(p_tbl, hwnd)
        return True
    except Exception:
        return False


iniciar_chrome_beta = iniciar_chrome_flow


async def posicionar_janela_chrome(page, invisivel=False, modo_janela=None):
    """Mantem a janela do Chrome sempre em area valida (100, 80) — nunca em X negativo — e ajusta foco/segundo plano."""
    try:
        cdp = await page.context.new_cdp_session(page)
        win_info = await cdp.send("Browser.getWindowForTarget")
        win_id = win_info["windowId"]
        await cdp.send(
            "Browser.setWindowBounds",
            {
                "windowId": win_id,
                "bounds": {
                    "left": WINDOW_VALID_LEFT,
                    "top": WINDOW_VALID_TOP,
                    "width": WINDOW_WIDTH,
                    "height": WINDOW_HEIGHT,
                    "windowState": "normal",
                },
            },
        )
        if not invisivel:
            try:
                await cdp.send("Page.bringToFront")
            except Exception:
                pass
        await cdp.detach()

        modo = (modo_janela or carregar_config().get("modo_janela") or "virtual_desktop").strip().lower()
        if invisivel:
            enviar_janela_chrome_segundo_plano_windows(
                CHROME_PORT,
                usar_virtual_desktop=(modo == "virtual_desktop"),
            )
        else:
            focar_janela_chrome_windows(CHROME_PORT)

        controlar_visibilidade_taskbar(visivel=not invisivel, porta=CHROME_PORT)
        return True
    except Exception as e:
        print(f"[!] Aviso ao posicionar janela via CDP: {e}")
        return False


async def preparar_janela_para_disparo(page, modo_janela=None) -> bool:
    """Garante area valida (100, 80) e, em visible_focus, foco real na janela antes de digitar e clicar."""
    if not page or not hasattr(page, "context"):
        return False
    cfg = carregar_config()
    modo = (modo_janela or cfg.get("modo_janela") or "virtual_desktop").strip().lower()
    if modo == "visible_focus":
        return await posicionar_janela_chrome(page, invisivel=False, modo_janela=modo)
    return await posicionar_janela_chrome(page, invisivel=True, modo_janela=modo)


async def obter_parametros_pagina(page):
    """Extrai bl, fsid, atToken e endpointPrefix da pagina do Flow (compativel com isolatedContext do Patchright)."""
    params = await page.evaluate(r"""() => {
        const html = document.documentElement.innerHTML;
        const wiz = window.WIZ_global_data || {};
        const blMatch = html.match(/cfb2h":"(boq_labs[^"]+)"/);
        const fsidMatch = html.match(/FdrFJe":"(-?[0-9]+)"/);
        const atMatch = html.match(/SNlM0e":"([^"]+)"/);
        const epMatch = html.match(/Im6cmf":"([^"]+)"/);
        const atToken = wiz.SNlM0e || (atMatch ? atMatch[1] : '');
        const rawEp = wiz.Im6cmf || (epMatch ? epMatch[1] : '/_/AiSandboxAngularFrontend');
        const endpointPrefix = rawEp.replace(/\\\//g, '/');
        const pathname = window.location.pathname;
        const pathParts = pathname.split('/project/');
        const projectId = pathParts.length > 1 ? pathParts[1].split('/')[0] : '';
        return {
            bl: wiz.cfb2h || (blMatch ? blMatch[1] : ''),
            fsid: wiz.FdrFJe || (fsidMatch ? fsidMatch[1] : ''),
            atToken: atToken,
            endpointPrefix: endpointPrefix,
            pathname: pathname,
            projectId: projectId
        };
    }""")
    return params


async def criar_projeto(page):
    """Entra no site do Flow, abre a aba Projects (UI Dez/2026) se necessario e clica em 'New project' ate abrir o projeto em modo MODEL."""
    sels = carregar_seletores()["selectors"]
    try:
        if "flow.google.com" not in page.url.lower() or "project" in page.url.lower():
            await page.goto("https://flow.google.com/", wait_until="domcontentloaded")
            await asyncio.sleep(3)

        btn = page.locator(sels["new_project_btn"]).first
        projects_tab = page.locator(
            sels.get(
                "projects_tab",
                'button:has-text("Projects"), button:has-text("Projetos")',
            )
        ).first
        clicou_projects = False
        for tick in range(18):
            if await btn.count() > 0 and await btn.is_visible():
                await btn.click()
                break
            if not clicou_projects and tick >= 2 and await projects_tab.count() > 0:
                try:
                    await projects_tab.click()
                    clicou_projects = True
                    await asyncio.sleep(1.5)
                    continue
                except Exception:
                    pass
            await asyncio.sleep(1)

        for _ in range(20):
            if "project" in page.url.lower():
                editor = page.locator(".ProseMirror").first
                if await editor.count() > 0:
                    await asyncio.sleep(1.5)
                    rc_cnt = await page.locator('iframe[src*="recaptcha/enterprise/anchor"]').count()
                    if rc_cnt == 0:
                        await page.reload(wait_until="domcontentloaded")
                        await asyncio.sleep(3.0)
                    await ir_para_galeria(page)
                    return True
            await asyncio.sleep(1)
    except Exception as e:
        print(f"[!] Erro ao criar projeto: {e}")
    return False


async def fechar_avisos(page):
    """Fecha o modal de novidades do Flow (flow-change-log-modal), que cobre a tela e bloqueia o botao de gerar."""
    sels = carregar_seletores()["selectors"]
    modal_sel = sels.get("changelog_modal", "flow-change-log-modal")
    fechar_sel = sels.get(
        "changelog_close_btn",
        'button:has-text("Get started"), button:has-text("Começar"), button:has-text("Comecar")',
    )
    try:
        modal = page.locator(modal_sel)
        if await modal.count() == 0:
            return False
        fechar = modal.locator(fechar_sel).first
        for _ in range(12):
            if await modal.count() == 0:
                return True
            if await fechar.count() > 0 and await fechar.is_enabled():
                await fechar.click()
                await asyncio.sleep(0.6)
                if await modal.count() == 0:
                    return True
            # "Get started" so libera depois de passar os slides. O conteudo fica num iframe de outro
            # dominio (gstatic), entao a seta de avancar e clicada por posicao dentro dele.
            quadro = modal.locator(sels.get("changelog_iframe", "iframe.change-log-modal-iframe")).first
            box = await quadro.bounding_box() if await quadro.count() > 0 else None
            if box:
                await page.mouse.click(box["x"] + box["width"] * 0.735, box["y"] + box["height"] * 0.868)
                await asyncio.sleep(0.7)
            else:
                await page.keyboard.press("Escape")
                await asyncio.sleep(0.4)
        return await modal.count() == 0
    except Exception:
        return False


def _limpar_nome_opcao_modelo(texto: str) -> str:
    """Normaliza texto de opcao de modelo no menu (remove icones, emojis e sufixos multi-linha como 'Leaving Dec 22')."""
    primeira_linha = (texto or "").splitlines()[0] if texto else ""
    limpo = (
        primeira_linha.replace("arrow_drop_down", "")
        .replace("volume_up", "")
        .replace("🍌", "")
    )
    return re.sub(r"\s+", " ", limpo).strip()


async def _exigir_foco_no_editor(page):
    """Ctrl+A + Backspace fora da caixa de texto seleciona a grade do projeto e manda as midias para a lixeira."""
    if not await page.evaluate("() => !!document.activeElement?.closest('.ProseMirror')"):
        raise RuntimeError("Cursor fora da caixa de prompt do Flow: nada foi digitado nem apagado.")


async def entrar_modo_animate(page):
    """UI de dez/2026: os espacos Start/End so existem no comando /animate."""
    sels = carregar_seletores()["selectors"]
    remover = page.locator('button[aria-label="Remove command"]:visible').first
    if await remover.count() > 0:
        await remover.click()
        await asyncio.sleep(0.6)
    await page.locator(sels["prompt_editor"]).first.click()
    await asyncio.sleep(0.2)
    await _exigir_foco_no_editor(page)
    await page.keyboard.type("/")
    await asyncio.sleep(0.8)
    await page.locator('button:has-text("/animate"):visible').first.click(timeout=5000)
    await asyncio.sleep(1.0)


def modo_do_item(item) -> str:
    """Comando de geracao direta que o item exige: image, video ou animate (frames Start/End)."""
    if str(item.get("tipo") or "video").lower().strip() in ("imagem", "image", "img"):
        return "image"
    return "animate" if (item.get("imagem_in") or item.get("imagem_out")) else "video"


async def ir_para_galeria(page) -> bool:
    """Gera sempre pela galeria (All media, /project/<id>): sai de /chat/, /edit/, /tools etc."""
    m = re.match(r"^(https://flow\.google\.com/project/[^/?#]+)/[^?#]", page.url or "")
    if not m:
        return False
    await page.goto(m.group(1), wait_until="domcontentloaded")
    await page.locator(".ProseMirror:visible").first.wait_for(timeout=20000)
    await asyncio.sleep(1.5)
    return True


async def garantir_modo_modelo(page, tipo: str = "video") -> bool:
    """
    Deixa a galeria do projeto com o comando direto certo ativo (/image, /video ou /animate).
    Desde dez/2026 o menu nao tem abas Image/Video: o modo e o comando. Sem comando, o envio vai
    para o agente, que abre um chat.
    """
    sels = carregar_seletores()["selectors"]
    modo = {"imagem": "image", "img": "image"}.get(str(tipo).lower(), str(tipo).lower())
    try:
        await fechar_avisos(page)
        await ir_para_galeria(page)

        chip = page.locator(sels.get("command_chip", "flow-direct-command-chip")).first
        st = page.locator(sels["settings_trigger"]).first
        if await chip.count() > 0:
            if modo in (await chip.inner_text()).lower() and await st.count() > 0:
                return True
            await page.locator(sels.get("remove_command_btn", 'button[aria-label="Remove command"]:visible')).first.click(timeout=3000)
            await asyncio.sleep(0.6)

        ed = page.locator(sels["prompt_editor"]).first
        await ed.click(timeout=5000)
        await asyncio.sleep(0.2)
        await _exigir_foco_no_editor(page)
        await page.keyboard.press("Control+a")
        await page.keyboard.press("Backspace")
        await page.keyboard.type("/")
        await asyncio.sleep(0.8)
        await page.locator(f'button:has-text("/{modo}"):visible').first.click(timeout=5000)

        for _ in range(12):
            if await chip.count() > 0 and await st.count() > 0:
                return True
            await asyncio.sleep(0.25)
    except Exception as e:
        print(f"[!] Aviso ao garantir o comando /{modo} no Flow: {e}")
    return False


async def exigir_modo(page, item):
    if not await garantir_modo_modelo(page, tipo=modo_do_item(item)):
        raise ErroUIFluxo(f"Nao gerei: o Flow nao ativou o comando /{modo_do_item(item)} na galeria.")


async def _selecionar_proporcao_no_menu(page, proporcao: str, sels: dict):
    """Seleciona a proporcao tanto nos botoes inline (Video) quanto no dropdown aspect-ratio-menu-trigger (Image Dez/2026)."""
    if not proporcao:
        return
    ar_dd = page.locator(
        sels.get(
            "aspect_ratio_dropdown",
            '.cdk-overlay-container button.aspect-ratio-menu-trigger, .cdk-overlay-container button[aria-label^="Aspect ratio"]',
        )
    ).first
    if await ar_dd.count() > 0 and await ar_dd.is_visible():
        atual_ar = (await ar_dd.inner_text()).strip()
        if not re.search(rf"(?<!\d){re.escape(proporcao)}(?!\d)", atual_ar):
            await ar_dd.click()
            await asyncio.sleep(0.5)
            ar_opts = page.locator('.cdk-overlay-container [role="menuitemradio"], .cdk-overlay-container [role="menuitem"], .cdk-overlay-container button')
            total_ar = await ar_opts.count()
            rgx_ar = re.compile(rf"^\s*{re.escape(proporcao)}(?:\b|\s|$)")
            for idx in range(total_ar - 1, -1, -1):
                el = ar_opts.nth(idx)
                txt = (await el.inner_text()).strip()
                if rgx_ar.search(txt):
                    await el.click()
                    await asyncio.sleep(0.4)
                    return
            await page.keyboard.press("Escape")
            await asyncio.sleep(0.3)
        return

    prop_btn = page.locator(f'.cdk-overlay-container button:has-text("{proporcao}")').first
    if await prop_btn.count() > 0:
        await prop_btn.click()
        await asyncio.sleep(0.3)


async def limpar_barra_prompt(page):
    """Remove ingredientes/frames anteriores e limpa o texto da caixa de prompt."""
    sels = carregar_seletores()["selectors"]
    try:
        clear_btn = page.locator(sels["clear_prompt_btn"]).first
        if await clear_btn.count() > 0:
            await clear_btn.click()
            await asyncio.sleep(0.4)
        chips = page.locator(sels["image_ingredient_chip"])
        while await chips.count() > 0:
            await chips.first.click()
            await asyncio.sleep(0.3)
    except Exception:
        pass


async def configurar_geracao(page, item, config):
    """Configura no menu do Flow: Modo (Video/Image), Submodo (Frames/Ingredients), Modelo, Proporcao, Resolucao, Duracao e Quantidade."""
    sels = carregar_seletores()["selectors"]
    tipo = item.get("tipo", "video")
    modelo_raw = item.get("modelo") or (config.get("modelo_video") if tipo == "video" else config.get("modelo_imagem"))
    modelo_alvo = resolver_nome_modelo(modelo_raw, tipo)
    proporcao = item.get("proporcao") or config.get("proporcao", "16:9")
    duracao = item.get("duracao") or config.get("duracao", "8s")
    resolucao = item.get("resolucao") or config.get("resolucao", "720p")
    quantidade = item.get("quantidade") or config.get("quantidade", "x1")

    submodo_cfg = str(config.get("submodo_video", "auto")).lower()
    if item.get("imagem_in") or item.get("imagem_out"):
        submodo = "frames"
    elif item.get("ingredientes"):
        submodo = "ingredients"
        # O Flow recusa imagem de ingrediente em 4s ("cannot use image ingredients with the currently
        # selected duration"): o clique em gerar nao dispara nada e vira "media_id vazio".
        if tipo == "video":
            duracao = "8s"
    elif submodo_cfg in ("frames", "ingredients"):
        submodo = submodo_cfg
    else:
        submodo = "ingredients"

    try:
        await garantir_modo_modelo(page, tipo=modo_do_item(item))
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.3)
        await limpar_barra_prompt(page)
        await garantir_modo_modelo(page, tipo=modo_do_item(item))
        btn = page.locator(sels["settings_trigger"]).first
        if await btn.count() == 0:
            return
        await btn.click()
        await asyncio.sleep(0.8)

        # 1. Selecionar aba Video ou Image
        tab_btn = page.locator(sels["tab_image"] if tipo == "imagem" else sels["tab_video"]).first
        if await tab_btn.count() > 0:
            await tab_btn.click()
            await asyncio.sleep(0.5)

        # 2. Se for Video, selecionar submodo Frames ou Ingredients
        if tipo == "video":
            sub_btn = page.locator(
                sels["submode_frames"] if submodo == "frames" else sels["submode_ingredients"]
            ).first
            if await sub_btn.count() > 0:
                await sub_btn.click()
                await asyncio.sleep(0.4)

        # 3. Selecionar Modelo no dropdown
        dropdown = page.locator(sels["model_dropdown"]).first
        if await dropdown.count() > 0:
            texto_atual = _limpar_nome_opcao_modelo(await dropdown.inner_text())
            if modelo_alvo.lower() not in texto_atual.lower():
                await dropdown.click()
                await asyncio.sleep(0.8)
                opcoes = page.locator(sels["model_options"])
                total_opcoes = await opcoes.count()
                clicou = False
                for idx in range(total_opcoes - 1, -1, -1):
                    el = opcoes.nth(idx)
                    txt_limpo = _limpar_nome_opcao_modelo(await el.inner_text())
                    if modelo_alvo.lower() == txt_limpo.lower():
                        await el.click()
                        clicou = True
                        break
                if not clicou:
                    for idx in range(total_opcoes - 1, -1, -1):
                        el = opcoes.nth(idx)
                        txt_raw = (await el.inner_text()).strip()
                        txt_limpo = _limpar_nome_opcao_modelo(txt_raw)
                        if modelo_alvo.lower() in txt_limpo.lower() and "arrow_drop_down" not in txt_raw:
                            await el.click()
                            clicou = True
                            break
                await asyncio.sleep(0.5)

        # 4. Selecionar Proporcao (suporta botoes inline no Video e dropdown no Image Dez/2026)
        await _selecionar_proporcao_no_menu(page, proporcao, sels)

        # 5. Selecionar Resolucao e Duracao (apenas Video)
        if tipo == "video":
            if resolucao:
                res_btn = page.locator(f'.cdk-overlay-container button:has-text("{resolucao}")').first
                if await res_btn.count() > 0:
                    await res_btn.click()
                    await asyncio.sleep(0.3)
            if duracao:
                dur_btn = page.locator(f'.cdk-overlay-container button:has-text("{duracao}")').first
                if await dur_btn.count() > 0:
                    await dur_btn.click()
                    await asyncio.sleep(0.3)

        # 6. Selecionar Quantidade
        if quantidade:
            qtd_btn = page.locator(f'.cdk-overlay-container button:has-text("{quantidade}")').first
            if await qtd_btn.count() > 0:
                await qtd_btn.click()
                await asyncio.sleep(0.3)

        await page.keyboard.press("Escape")
        await asyncio.sleep(0.4)
    except Exception as e:
        print(f"[!] Aviso ao configurar menu do Flow: {e}")
        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass


async def anexar_midia_no_slot(page, seletor_botao_slot, caminho_arquivo, nome_slot="Slot"):
    sels = carregar_seletores()["selectors"]
    caminho_abs = resolver_caminho_midia(caminho_arquivo)
    if not caminho_abs or not os.path.exists(caminho_abs):
        print(f"    [!] Arquivo de {nome_slot} nao encontrado: {caminho_arquivo}")
        return False

    nome_arq = os.path.basename(caminho_abs)
    nome_sem_ext = os.path.splitext(nome_arq)[0][:25]

    try:
        slot_btn = page.locator(seletor_botao_slot).first
        if await slot_btn.count() == 0:
            return False

        await slot_btn.click()
        await asyncio.sleep(0.8)

        item_existente = page.locator(f'.cdk-overlay-container button:has-text("{nome_sem_ext}")').first
        if await item_existente.count() == 0:
            upload_btn = page.locator(sels["upload_media_btn"]).first
            if await upload_btn.count() > 0:
                async with page.expect_file_chooser(timeout=10000) as fc_info:
                    await upload_btn.click()
                fc = await fc_info.value
                await fc.set_files(caminho_abs)

                for _ in range(30):
                    await asyncio.sleep(1)
                    overlay_txt = await page.evaluate(
                        "() => document.querySelector('.cdk-overlay-container')?.innerText || ''"
                    )
                    if "Uploading" not in overlay_txt and nome_sem_ext.lower() in overlay_txt.lower():
                        break

        item_btn = page.locator(f'.cdk-overlay-container button:has-text("{nome_sem_ext}")').first
        if await item_btn.count() > 0:
            await item_btn.click()
            await asyncio.sleep(0.5)
            add_btn = page.locator('.cdk-overlay-container button.detail-add-to-prompt-btn, .cdk-overlay-container button:has-text("Add to prompt"), .cdk-overlay-container button:has-text("Adicionar ao prompt")').first
            if await add_btn.count() > 0:
                await add_btn.click()
                await asyncio.sleep(0.6)
            else:
                await page.keyboard.press("Escape")
                await asyncio.sleep(0.3)
            return True
        else:
            await page.keyboard.press("Escape")
            return False
    except Exception:
        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass
        return False


class TermoPendente(RuntimeError):
    """O Google pediu um aceite que so o dono da conta pode dar."""


class AtividadeIncomum(RuntimeError):
    """O Google Flow exibiu alerta de atividade incomum ou limite de taxa: abortar imediatamente sem retentar."""


class ErroUIFluxo(RuntimeError):
    """O Google Flow exibiu um erro visivel na interface ao tentar gerar."""


PADROES_ATIVIDADE_INCOMUM = (
    ("unusual_activity", re.compile(r"unusual\s+activity|public_error_unusual_activity", re.IGNORECASE)),
    ("atividade_incomum", re.compile(r"atividade\s+incomum", re.IGNORECASE)),
    ("too_many_requests", re.compile(r"too\s+many\s+requests|muitas\s+solicita[cç][oõ]es", re.IGNORECASE)),
    ("rate_limit", re.compile(r"rate\s*limit|limite\s+de\s+taxa|resource_exhausted", re.IGNORECASE)),
    ("daily_limit", re.compile(r"daily\s+limit|limite\s+di[aá]rio|quota\s+exceeded", re.IGNORECASE)),
    ("temporarily_unavailable", re.compile(r"temporarily\s+unavailable|temporariamente\s+indispon[ií]vel", re.IGNORECASE)),
    ("try_again_later", re.compile(r"try\s+again\s+later|tente\s+novamente\s+mais\s+tarde", re.IGNORECASE)),
)

PADROES_ERRO_UI_FLOW = (
    ("something_went_wrong", re.compile(r"something\s+went\s+wrong|algo\s+deu\s+errado", re.IGNORECASE)),
    ("ingredient_duration", re.compile(r"cannot\s+use\s+image\s+ingredients", re.IGNORECASE)),
    ("unable_to_generate", re.compile(r"couldn'?t\s+generate|unable\s+to\s+generate|failed\s+to\s+generate|n[aã]o\s+foi\s+poss[ií]vel\s+gerar", re.IGNORECASE)),
)


def _extrair_trecho_relevante(texto: str, regex: re.Pattern, limite: int = 240) -> str:
    linhas = [re.sub(r"\s+", " ", ln).strip() for ln in str(texto or "").splitlines()]
    linhas = [ln for ln in linhas if ln]
    for i, ln in enumerate(linhas):
        if regex.search(ln):
            # Se a linha seguinte complementar um toast curto (ex.: titulo + subtitulo), junta.
            trecho = ln
            if len(trecho) < 90 and i + 1 < len(linhas) and len(linhas[i + 1]) <= 140:
                prox = linhas[i + 1]
                if prox.lower() not in ("close", "fechar", "dismiss", "ok", "got it"):
                    trecho = f"{trecho} — {prox}"
            return trecho[:limite]
    limpo = re.sub(r"\s+", " ", str(texto or "")).strip()
    m = regex.search(limpo)
    if m:
        ini = max(0, m.start() - 60)
        fim = min(len(limpo), m.end() + 140)
        return limpo[ini:fim].strip()[:limite]
    return limpo[:limite]


def classificar_texto_alerta_fluxo(texto: str) -> dict | None:
    """Classifica texto de toast/banner/RPC do Flow sem perder a mensagem real exibida."""
    if not texto or not isinstance(texto, str):
        return None
    for nome, rgx in PADROES_ATIVIDADE_INCOMUM:
        if rgx.search(texto):
            return {
                "tipo": "unusual_activity",
                "padrao": nome,
                "mensagem": _extrair_trecho_relevante(texto, rgx),
            }
    for nome, rgx in PADROES_ERRO_UI_FLOW:
        if rgx.search(texto):
            return {
                "tipo": "erro_ui",
                "padrao": nome,
                "mensagem": _extrair_trecho_relevante(texto, rgx),
            }
    return None


async def salvar_print_alerta_fluxo(page, prefixo: str = "unusual_activity") -> str | None:
    """Salva um print diagnostico leve da aba do Flow na pasta diagnostics/ (e espelha nos logs do gateway se existir)."""
    if not page:
        return None
    try:
        if hasattr(page, "is_closed") and page.is_closed():
            return None
        os.makedirs(DIAGNOSTICS_DIR, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        seguro = re.sub(r"[^a-zA-Z0-9_-]+", "_", prefixo)[:40] or "alerta"
        nome = f"alerta_{seguro}_{ts}.png"
        destino = os.path.join(DIAGNOSTICS_DIR, nome)
        await page.screenshot(path=destino, full_page=False)
        # Espelha uma copia leve na pasta de logs do flow-gateway, se existir no workspace
        gw_data = os.environ.get(
            "FLOW_GATEWAY_DADOS",
            os.path.join(os.path.dirname(os.path.dirname(BASE_DIR)), "data", "flow_gateway"),
        )
        if gw_data and os.path.isdir(gw_data):
            try:
                pasta_logs = os.path.join(gw_data, "logs")
                os.makedirs(pasta_logs, exist_ok=True)
                shutil.copy2(destino, os.path.join(pasta_logs, nome))
            except Exception:
                pass
        return destino
    except Exception:
        return None


async def _coletar_candidatos_alerta_dom(page) -> list[dict]:
    """Coleta candidatos visiveis de alertas, snackbars e erros no DOM do Google Flow."""
    if not page:
        return []
    try:
        if hasattr(page, "is_closed") and page.is_closed():
            return []
        candidatos = await page.evaluate("""() => {
            const visivel = (el) => {
                if (!el) return false;
                const st = window.getComputedStyle(el);
                if (!st || st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity || '1') === 0) {
                    return false;
                }
                const r = el.getBoundingClientRect();
                return r.width > 0 && r.height > 0;
            };
            const seletores = [
                '[role="alert"]',
                '[role="alertdialog"]',
                '[role="status"]',
                '[aria-live="assertive"]',
                '[aria-live="polite"]',
                'snack-bar-container',
                '.mat-mdc-snack-bar-container',
                '.mat-mdc-snack-bar-label',
                '.mdc-snackbar__label',
                '.mat-mdc-dialog-container',
                '.cdk-overlay-container',
                '[class*="toast"]',
                '[class*="snackbar"]',
                '[class*="banner"]',
                '[class*="error"]',
                '[class*="alert"]'
            ];
            const vistos = new Set();
            const saida = [];
            for (const sel of seletores) {
                for (const el of document.querySelectorAll(sel)) {
                    if (!visivel(el)) continue;
                    const txt = (el.innerText || el.textContent || '').trim();
                    if (!txt || txt.length < 4 || vistos.has(txt)) continue;
                    vistos.add(txt);
                    saida.push({ fonte: sel, texto: txt.slice(0, 1200) });
                }
            }
            const corpo = (document.body && document.body.innerText) ? document.body.innerText : '';
            if (corpo) {
                const linhas = corpo.split(/\\n+/).map(s => s.trim()).filter(Boolean);
                const rgx = /unusual activity|atividade incomum|too many requests|rate limit|temporarily unavailable|try again later|daily limit|something went wrong|algo deu errado|cannot use image ingredients|limite di[aá]rio/i;
                for (const ln of linhas) {
                    if (rgx.test(ln) && !vistos.has(ln)) {
                        vistos.add(ln);
                        saida.push({ fonte: 'body', texto: ln.slice(0, 500) });
                    }
                }
            }
            return saida;
        }""")
        return candidatos if isinstance(candidatos, list) else []
    except Exception:
        return []


def _chave_alerta_dom(mensagem: str) -> str:
    return re.sub(r"\s+", " ", str(mensagem or "")).strip().lower()


async def _listar_alertas_unusual_dom(page) -> list[str]:
    """Lista chaves normalizadas de alertas unusual_activity ja presentes no DOM (cards antigos)."""
    candidatos = await _coletar_candidatos_alerta_dom(page)
    chaves = []
    for item in candidatos:
        if not isinstance(item, dict):
            continue
        res = classificar_texto_alerta_fluxo(item.get("texto") or "")
        if res and res.get("tipo") == "unusual_activity":
            chaves.append(_chave_alerta_dom(res.get("mensagem") or ""))
    return chaves


async def detectar_alerta_fluxo(page, ignorar_unusual_anteriores: list[str] | None = None) -> dict | None:
    """Inspeciona toasts, snackbars, banners e alertas visiveis na aba do Google Flow."""
    candidatos = await _coletar_candidatos_alerta_dom(page)
    if not candidatos:
        return None

    restantes_ignorar = Counter(ignorar_unusual_anteriores) if ignorar_unusual_anteriores is not None else None
    erro_ui = None
    for item in candidatos:
        if not isinstance(item, dict):
            continue
        res = classificar_texto_alerta_fluxo(item.get("texto") or "")
        if not res:
            continue
        res["fonte"] = item.get("fonte") or "dom"
        if res["tipo"] == "unusual_activity":
            if restantes_ignorar is not None:
                chave = _chave_alerta_dom(res.get("mensagem") or "")
                if restantes_ignorar[chave] > 0:
                    restantes_ignorar[chave] -= 1
                    continue
            return res
        if not erro_ui:
            erro_ui = res
    return erro_ui


async def checar_atividade_incomum(
    page,
    texto_rpc: str = "",
    tirar_print: bool = True,
    ignorar_dom_anteriores: list[str] | None = None,
) -> dict | None:
    """Verifica alertas reais na aba (e no RPC, se houver).
    Se detectar atividade incomum / rate limit, salva print diagnostico e levanta AtividadeIncomum imediatamente."""
    alerta = await detectar_alerta_fluxo(page, ignorar_unusual_anteriores=ignorar_dom_anteriores)
    if (not alerta or alerta.get("tipo") != "unusual_activity") and texto_rpc:
        alerta_rpc = classificar_texto_alerta_fluxo(texto_rpc)
        if alerta_rpc and (alerta_rpc.get("tipo") == "unusual_activity" or not alerta):
            alerta_rpc["fonte"] = "rpc"
            alerta = alerta_rpc
    if alerta and alerta.get("tipo") == "unusual_activity":
        screenshot_path = None
        if tirar_print:
            screenshot_path = await salvar_print_alerta_fluxo(page, prefixo=alerta.get("padrao") or "unusual_activity")
        msg = f"UNUSUAL_ACTIVITY: {alerta['mensagem']}"
        if screenshot_path:
            print(f"[!] Alerta critico do Google Flow detectado ({alerta['padrao']}): {alerta['mensagem']} | print: {screenshot_path}")
        else:
            print(f"[!] Alerta critico do Google Flow detectado ({alerta['padrao']}): {alerta['mensagem']}")
        raise AtividadeIncomum(msg)
    return alerta


async def checar_termo_de_direitos(page):
    """Ao subir uma imagem, o Flow pode pedir o aceite "Rights to use this image". O robo NAO aceita pelo dono:
    cancela, recarrega a pagina (para nao deixar a tela travada para o proximo job) e devolve um erro claro."""
    try:
        aberto = await page.evaluate(
            "() => /Rights to use this image|Direitos de uso d/i.test(document.querySelector('.cdk-overlay-container')?.innerText || '')"
        )
    except Exception:
        return
    if not aberto:
        return
    try:
        cancelar = page.locator('.cdk-overlay-container button:text-is("Cancel"), .cdk-overlay-container button:text-is("Cancelar")').first
        if await cancelar.count() > 0:
            await cancelar.click()
        await asyncio.sleep(0.5)
        await page.reload(wait_until="domcontentloaded")
        await asyncio.sleep(3.5)
    except Exception:
        pass
    raise TermoPendente(
        "O Google Flow pede o aceite do termo de direitos de imagem ('Rights to use this image') antes de aceitar "
        "imagens enviadas. O dono da conta precisa abrir o Flow, enviar uma imagem uma vez e clicar em 'I agree'."
    )


async def aplicar_frames_e_ingredientes(page, item):
    sels = carregar_seletores()["selectors"]
    tem_anexos = bool(item.get("imagem_in") or item.get("imagem_out") or item.get("ingredientes"))
    if tem_anexos:
        await limpar_barra_prompt(page)
    await exigir_modo(page, item)

    # Anexo que falha nao pode virar geracao so por texto (sai outro personagem): aborta antes de gerar.
    frames = [("imagem_in", "slot_start_frame", "Frame IN (Start)"), ("imagem_out", "slot_end_frame", "Frame OUT (End)")]
    frames = [f for f in frames if item.get(f[0])]
    if frames and await page.locator(sels[frames[0][1]]).count() == 0:
        try:
            await entrar_modo_animate(page)
        except Exception as e:
            raise RuntimeError(f"Nao gerei: nao abri o modo /animate do Flow ({type(e).__name__}).") from None

    for campo, slot, nome in frames:
        ok = await anexar_midia_no_slot(page, sels[slot], item[campo], nome)
        if not ok or await page.locator(sels[slot]).count() > 0:
            await checar_termo_de_direitos(page)
            raise RuntimeError(f"Nao gerei: o Flow nao anexou o {nome}.")

    if item.get("swap_frames"):
        swap_btn = page.locator(sels["swap_frames_btn"]).first
        if await swap_btn.count() > 0:
            await swap_btn.click()
            await asyncio.sleep(0.4)

    for ing in item.get("ingredientes") or []:
        if not await anexar_midia_no_slot(page, sels["slot_ingredients"], ing, "Ingrediente"):
            await checar_termo_de_direitos(page)
            raise RuntimeError("Nao gerei: o Flow nao anexou um dos ingredientes.")

    if tem_anexos:
        await checar_termo_de_direitos(page)


def extrair_media_id_video(body, project_id=""):
    sels = carregar_seletores()
    poll_rpc = sels["rpc_ids"]["status_poll"]
    video_rpcs = tuple(sels["rpc_ids"]["video_generate"] + [poll_rpc])
    for line in body.split("\n"):
        line = line.strip()
        if line.startswith("[") and any(rpc in line for rpc in video_rpcs):
            try:
                parsed = json.loads(line)
                rpc_id = parsed[0][1]
                inner_str = parsed[0][2]
                if inner_str:
                    inner = json.loads(inner_str)
                    if rpc_id == poll_rpc:
                        if inner and len(inner) > 2 and inner[2]:
                            for _it in inner[2]:
                                if _it and isinstance(_it[0], str) and _it[0] not in IDS_VIDEO_CONHECIDOS:
                                    return _it[0], None
                            return inner[2][0][0], None
                    if rpc_id in sels["rpc_ids"]["video_generate"]:
                        if rpc_id in ("Z9cAtf", "iFxMud") and isinstance(inner, list) and inner and isinstance(inner[0], list) and isinstance(inner[0][0], str):
                            cand = inner[0][0]
                            if cand not in IDS_VIDEO_CONHECIDOS and (not project_id or cand.lower() != project_id.lower()):
                                return cand, None
                        if inner and len(inner) > 3 and inner[3]:
                            return inner[3][0][0], None
                    uuids = re.findall(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", inner_str)
                    for u in uuids:
                        if not project_id or u.lower() != project_id.lower():
                            return u, None
                else:
                    error_info = parsed[0][5] if len(parsed[0]) > 5 else None
                    return None, error_info
            except Exception as e:
                return None, str(e)
    return None, "Padrao de Media ID nao encontrado na resposta"


def extrair_media_id_ogiz0b(body, project_id):
    sels = carregar_seletores()
    img_rpcs = sels["rpc_ids"]["image_generate"]
    for line in body.split("\n"):
        line = line.strip()
        if line.startswith("[") and any(rpc in line for rpc in img_rpcs):
            try:
                parsed = json.loads(line)
                inner_str = parsed[0][2]
                if not inner_str:
                    error_info = parsed[0][5] if len(parsed[0]) > 5 else None
                    return None, error_info
                uuids = re.findall(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", inner_str)
                for u in uuids:
                    if u.lower() != project_id.lower():
                        return u, None
            except Exception as e:
                return None, str(e)
    return None, "Padrao ogiZ0b nao encontrado na resposta"


IDS_VIDEO_CONHECIDOS = set()


class ModeloNaoConfirmado(RuntimeError):
    """O menu do Flow nao confirmou o modelo pedido: melhor nao gerar do que gastar credito."""


async def garantir_modelo_video(page, item):
    """Confere no menu, antes de cada video, o modelo marcado (e 0 creditos no Lower Priority).
    Tenta corrigir; se nao confirmar, levanta ModeloNaoConfirmado e nada e gerado."""
    sels = carregar_seletores()["selectors"]
    alvo = resolver_nome_modelo(item.get("modelo") or carregar_config().get("modelo_video"), "video")
    visto = "menu de configuracoes nao abriu"
    for _ in range(3):
        try:
            for _ in range(2):  # fecha lista e menu que tenham ficado abertos
                await page.keyboard.press("Escape")
                await asyncio.sleep(0.3)
            await garantir_modo_modelo(page, tipo=modo_do_item(item))
            await page.locator(sels["settings_trigger"]).first.click(timeout=5000)
            await asyncio.sleep(0.8)
            aba = page.locator(sels["tab_video"]).first
            if await aba.count() > 0:
                await aba.click()
                await asyncio.sleep(0.5)
            dropdown = page.locator(sels["model_dropdown"]).first
            atual = _limpar_nome_opcao_modelo(await dropdown.inner_text(timeout=5000))
            if atual != alvo:
                await dropdown.click()
                await asyncio.sleep(0.8)
                opcoes = page.locator(sels["model_options"])
                for idx in range(await opcoes.count() - 1, -1, -1):
                    if _limpar_nome_opcao_modelo(await opcoes.nth(idx).inner_text()) == alvo:
                        await opcoes.nth(idx).click()
                        break
                await asyncio.sleep(0.8)
                atual = _limpar_nome_opcao_modelo(await dropdown.inner_text(timeout=5000))
            menu = await page.evaluate("() => document.querySelector('.cdk-overlay-container')?.innerText || ''")
            gratis = bool(re.search(r"(?<![0-9])0 (credits|cr[eé]ditos)", menu))
            visto = f"marcado '{atual}', 0 creditos: {'sim' if gratis else 'nao'}"
            if atual == alvo and (gratis or "Lower Priority" not in alvo):
                await page.keyboard.press("Escape")
                await asyncio.sleep(0.4)
                return
        except Exception as e:
            visto = f"erro ao ler o menu ({type(e).__name__})"
    await page.keyboard.press("Escape")
    await asyncio.sleep(0.3)
    await page.keyboard.press("Escape")
    raise ModeloNaoConfirmado(f"Nao gerei: o Flow nao confirmou o modelo '{alvo}' ({visto}).")


async def gerar_video(page, item, params):
    sels_all = carregar_seletores()
    sels = sels_all["selectors"]
    poll_rpc = sels_all["rpc_ids"]["status_poll"]
    video_rpcs = list(sels_all["rpc_ids"]["video_generate"]) + [poll_rpc]
    project_id = params.get("projectId", "")
    prompt = item.get("prompt", "")
    try:
        await garantir_modo_modelo(page, tipo=modo_do_item(item))

        alerta_previo = await detectar_alerta_fluxo(page)
        if alerta_previo and alerta_previo.get("tipo") == "unusual_activity" and hasattr(page, "goto"):
            print("[!] Card antigo de unusual activity detectado no DOM antes do disparo; abrindo novo projeto limpo...")
            ok_novo = await criar_projeto(page)
            if ok_novo:
                await configurar_geracao(page, item, carregar_config())
                params_novo = await obter_parametros_pagina(page)
                if isinstance(params_novo, dict) and params_novo.get("projectId"):
                    params = params_novo
                    project_id = params.get("projectId", project_id)

        if hasattr(page, "reload"):
            try:
                if await page.locator('iframe[src*="recaptcha/enterprise/anchor"]').count() == 0:
                    await page.reload(wait_until="domcontentloaded")
                    await asyncio.sleep(3.2)
                    await configurar_geracao(page, item, carregar_config())
            except Exception:
                pass

        await aplicar_frames_e_ingredientes(page, item)
        await garantir_modelo_video(page, item)
        await preparar_janela_para_disparo(page)

        editor = page.locator(sels["prompt_editor"]).first
        await _digitar_prompt_humanizado(page, editor, prompt)

        gen_btn = page.locator(sels["start_generation_btn"]).first
        try:
            gbox = await gen_btn.bounding_box()
            if gbox:
                await page.mouse.move(
                    gbox["x"] + gbox["width"] * random.uniform(0.35, 0.65),
                    gbox["y"] + gbox["height"] * random.uniform(0.35, 0.65),
                    steps=random.randint(7, 12),
                )
                await asyncio.sleep(random.uniform(0.15, 0.30))
        except Exception:
            pass

        alertas_dom_antes = await _listar_alertas_unusual_dom(page)

        captured_media_id = []
        captured_rpc_texts = []
        captured_unusual_rpc = []

        async def on_resp(r):
            if any(f"rpcids={rpc}" in r.url for rpc in video_rpcs):
                try:
                    txt = await r.text()
                    if txt:
                        captured_rpc_texts.append(txt[:1500])
                        alerta_rpc = classificar_texto_alerta_fluxo(txt)
                        if alerta_rpc and alerta_rpc.get("tipo") == "unusual_activity":
                            captured_unusual_rpc.append(txt[:1500])
                        if r.status == 200:
                            mid, _ = extrair_media_id_video(txt, project_id)
                            if mid and mid not in IDS_VIDEO_CONHECIDOS and mid not in captured_media_id:
                                IDS_VIDEO_CONHECIDOS.add(mid)
                                captured_media_id.append(mid)
                except Exception:
                    pass

        page.on("response", on_resp)
        try:
            await gen_btn.click()
            for tick in range(60):
                if captured_media_id:
                    return captured_media_id[0]
                if captured_unusual_rpc:
                    await asyncio.sleep(0.6)
                    await checar_atividade_incomum(
                        page,
                        texto_rpc=captured_unusual_rpc[0],
                        tirar_print=True,
                        ignorar_dom_anteriores=alertas_dom_antes,
                    )
                if tick >= 2 and tick % 4 == 2:
                    await checar_atividade_incomum(
                        page,
                        tirar_print=True,
                        ignorar_dom_anteriores=alertas_dom_antes,
                    )
                await asyncio.sleep(0.5)
        finally:
            try:
                page.remove_listener("response", on_resp)
            except Exception:
                pass

        if captured_media_id:
            return captured_media_id[0]

        alerta = await checar_atividade_incomum(
            page,
            texto_rpc="\n".join(captured_rpc_texts),
            tirar_print=True,
            ignorar_dom_anteriores=alertas_dom_antes,
        )
        if alerta and alerta.get("mensagem"):
            raise ErroUIFluxo(f"Google Flow exibiu alerta: {alerta['mensagem']}")
        return None
    except (TermoPendente, ModeloNaoConfirmado, AtividadeIncomum, ErroUIFluxo):
        raise
    except Exception as e:
        print(f"[X] Erro ao disparar geracao de video: {e}")
        return None


URLS_IMAGEM_POR_ID = {}


async def _digitar_prompt_humanizado(page, editor, prompt: str):
    """Simula telemetria real de mouse + digitacao 100% por teclas reais (zero CDP insert_text)."""
    try:
        await page.mouse.move(random.randint(360, 520), random.randint(380, 480), steps=8)
        await asyncio.sleep(0.12)
        box = await editor.bounding_box()
        if box:
            await page.mouse.move(box["x"] + box["width"] * 0.35, box["y"] + box["height"] * 0.5, steps=8)
    except Exception:
        pass
    await editor.click()
    await _exigir_foco_no_editor(page)
    await page.keyboard.press("Control+A")
    await page.keyboard.press("Backspace")
    await asyncio.sleep(random.uniform(0.18, 0.35))

    texto = (prompt or "").replace("\r\n", "\n").replace("\r", "\n")
    if hasattr(page.keyboard, "type"):
        linhas = texto.split("\n")
        for li, linha in enumerate(linhas):
            idx = 0
            n = len(linha)
            while idx < n:
                ch = linha[idx]
                if ch in ",.!?;:":
                    chunk = ch
                    idx += 1
                    await page.keyboard.type(chunk, delay=random.randint(35, 78))
                    await asyncio.sleep(random.uniform(0.10, 0.22))
                else:
                    passo = random.randint(1, 4)
                    fim = min(idx + passo, n)
                    for pos in range(idx, fim):
                        if linha[pos] in ",.!?;:":
                            fim = pos
                            break
                    if fim == idx:
                        fim = idx + 1
                    chunk = linha[idx:fim]
                    idx = fim
                    await page.keyboard.type(chunk, delay=random.randint(32, 78))
                    await asyncio.sleep(random.uniform(0.015, 0.075))
            if li + 1 < len(linhas):
                await page.keyboard.press("Shift+Enter")
                await asyncio.sleep(random.uniform(0.08, 0.16))
    else:
        await editor.fill(texto)
    await asyncio.sleep(random.uniform(0.50, 0.85))


async def gerar_imagem(page, item, params):
    sels_all = carregar_seletores()
    sels = sels_all["selectors"]
    img_rpcs = sels_all["rpc_ids"]["image_generate"]
    img_tile_sel = sels["image_tile_img"]
    prompt = item.get("prompt", "")
    try:
        await garantir_modo_modelo(page, tipo=modo_do_item(item))
        if await page.locator('iframe[src*="recaptcha/enterprise/anchor"]').count() == 0:
            await page.reload(wait_until="domcontentloaded")
            await asyncio.sleep(3.2)
            await garantir_modo_modelo(page, tipo=modo_do_item(item))
            await configurar_geracao(page, item, carregar_config())

        for attempt in range(2):
            await aplicar_frames_e_ingredientes(page, item)
            await preparar_janela_para_disparo(page)

            editor = page.locator(sels["prompt_editor"]).first
            await _digitar_prompt_humanizado(page, editor, prompt)

            gen_btn = page.locator(sels["start_generation_btn"]).first
            try:
                gbox = await gen_btn.bounding_box()
                if gbox:
                    await page.mouse.move(gbox["x"] + gbox["width"] * 0.5, gbox["y"] + gbox["height"] * 0.5, steps=7)
                    await asyncio.sleep(0.12)
            except Exception:
                pass

            listar_tiles = """(sel) => Array.from(document.querySelectorAll(sel)).map(img => ({
                src: img.src || '', id: img.getAttribute('data-media-id') || ''
            })).filter(x => x.src && x.id)"""
            # Lido DEPOIS de anexar: a foto de referencia enviada tambem vira um tile na galeria.
            ids_antes = {t["id"] for t in await page.evaluate(listar_tiles, img_tile_sel)}

            def is_img_gen_rpc(r):
                return any(f"rpcids={rpc}" in r.url for rpc in img_rpcs)

            async with page.expect_response(is_img_gen_rpc, timeout=60000) as resp_info:
                await gen_btn.click()

            resp = await resp_info.value
            if resp.status != 200:
                return None

            media_id = None
            body = ""
            try:
                body = await resp.text()
                media_id, _ = extrair_media_id_ogiz0b(body, params.get("projectId", ""))
            except Exception:
                media_id = None

            if "UNUSUAL_ACTIVITY" in body and attempt == 0:
                print("[!] Auto-Healing Flow: PUBLIC_ERROR_UNUSUAL_ACTIVITY detectado. Recarregando sessao reCAPTCHA e tentando novamente...")
                await page.reload(wait_until="domcontentloaded")
                await asyncio.sleep(3.5)
                await configurar_geracao(page, item, carregar_config())
                continue

            if "UNUSUAL_ACTIVITY" in body or ("ERROR" in body and not media_id):
                return None

            novo_src = None
            dom_id = None
            for tick in range(90):
                await asyncio.sleep(1)
                tiles = await page.evaluate(listar_tiles, img_tile_sel)
                achado = next((t for t in tiles if t["id"] == media_id and t["id"] not in ids_antes), None)
                # Se o ID da resposta nao aparecer em 20 s, vale o primeiro tile novo.
                if not achado and tick >= 20:
                    achado = next((t for t in tiles if t["id"] not in ids_antes), None)
                if achado:
                    novo_src, dom_id = achado["src"], achado["id"]
                    break

            if not novo_src:
                return None
            URLS_IMAGEM_POR_ID[dom_id] = novo_src
            print(f"    [img] id_rpc={media_id} id_tile={dom_id}")
            return dom_id
        return None
    except (TermoPendente, ErroUIFluxo):
        raise
    except Exception as e:
        print(f"[X] Erro ao disparar geracao de imagem: {e}")
        return None


async def checar_status(page, media_id, params, tipo="video"):
    sels_all = carregar_seletores()
    poll_rpc = sels_all["rpc_ids"]["status_poll"]
    if tipo == "imagem":
        if media_id in URLS_IMAGEM_POR_ID:
            return True, URLS_IMAGEM_POR_ID[media_id]
        img_src = await page.evaluate(
            """(mId) => {
            const img = document.querySelector(`img[data-media-id="${mId}"], flow-image-tile img[src*="${mId}"]`);
            return img ? img.src : null;
        }""",
            media_id,
        )
        if img_src:
            URLS_IMAGEM_POR_ID[media_id] = img_src
            return True, img_src
        return False, None

    video_src = await page.evaluate(
        """(mId) => {
        const v = document.querySelector(`video[src*="${mId}"]`);
        return v ? v.src : null;
    }""",
        media_id,
    )
    if video_src and ("flow-content.google" in video_src or "/asb/" in video_src) and media_id in EDIT_IDS_POR_MEDIA_ID:
        return True, video_src

    result = await page.evaluate(
        """async (args) => {
        const [mediaId, bl, fsid, atToken, endpointPrefix, pathname, pollRpc] = args;
        const innerPayload = [null, null, [[mediaId]]];
        const fReq = [[[pollRpc, JSON.stringify(innerPayload), null, "generic"]]];
        const body = `f.req=${encodeURIComponent(JSON.stringify(fReq))}&at=${encodeURIComponent(atToken)}&`;
        const url = `${endpointPrefix}/data/batchexecute?rpcids=${pollRpc}&source-path=${encodeURIComponent(pathname)}&bl=${bl}&f.sid=${fsid}&hl=en&_reqid=${Math.floor(Math.random()*9000000)+1000000}&rt=c`;
        try {
            const res = await fetch(url, {
                method: 'POST',
                headers: {
                    'content-type': 'application/x-www-form-urlencoded;charset=UTF-8',
                    'x-same-domain': '1'
                },
                body: body,
                credentials: 'include'
            });
            return {status: res.status, text: await res.text()};
        } catch (e) {
            return {status: 0, text: ''};
        }
    }""",
        [
            media_id,
            params["bl"],
            params["fsid"],
            params["atToken"],
            params.get("endpointPrefix", "/_/AiSandboxAngularFrontend"),
            params.get("pathname", f"/project/{params['projectId']}"),
            poll_rpc,
        ],
    )

    body = result.get("text", "")
    for line in body.split("\n"):
        line = line.strip()
        if line.startswith("[") and poll_rpc in line:
            try:
                parsed = json.loads(line)
                inner_str = parsed[0][2]
                if inner_str:
                    inner = json.loads(inner_str)
                    try:
                        item_data = inner[2][0]
                        if len(item_data) > 2 and isinstance(item_data[2], str):
                            EDIT_IDS_POR_MEDIA_ID[media_id] = item_data[2]
                        status_arr = item_data[5][8]
                        if status_arr == [3]:
                            return True, inner
                        if isinstance(status_arr, list) and len(status_arr) > 0 and (status_arr[0] in (4, 5, 6, 7) or "ERROR" in str(status_arr).upper()):
                            raise RuntimeError(f"Geracao rejeitada pelo Google Flow: {status_arr}")
                    except RuntimeError:
                        raise
                    except Exception:
                        pass
                    return False, inner
            except RuntimeError:
                raise
            except Exception:
                pass

    return False, None


URLS_VIDEO_BAIXADAS = set()
EDIT_IDS_POR_MEDIA_ID = {}


async def obter_url_video_via_rpc_as29s(page, media_id, params):
    if not media_id:
        return None
    try:
        res_txt = await page.evaluate(
            """async (args) => {
            const [mediaId, bl, fsid, atToken, endpointPrefix, pathname] = args;
            const innerPayload = [mediaId];
            const fReq = [[["as29s", JSON.stringify(innerPayload), null, "generic"]]];
            const body = `f.req=${encodeURIComponent(JSON.stringify(fReq))}&at=${encodeURIComponent(atToken)}&`;
            const url = `${endpointPrefix}/data/batchexecute?rpcids=as29s&source-path=${encodeURIComponent(pathname)}&bl=${bl}&f.sid=${fsid}&hl=en&_reqid=${Math.floor(Math.random()*9000000)+1000000}&rt=c`;
            try {
                const r = await fetch(url, {
                    method: 'POST',
                    headers: {
                        'content-type': 'application/x-www-form-urlencoded;charset=UTF-8',
                        'x-same-domain': '1'
                    },
                    body,
                    credentials: 'include'
                });
                return await r.text();
            } catch (e) {
                return '';
            }
        }""",
            [
                media_id,
                params.get("bl", ""),
                params.get("fsid", ""),
                params.get("atToken", ""),
                params.get("endpointPrefix", "/_/AiSandboxAngularFrontend"),
                params.get("pathname", f"/project/{params.get('projectId', '')}"),
            ],
        )
        for line in (res_txt or "").splitlines():
            line = line.strip()
            if line.startswith("[") and "as29s" in line:
                try:
                    parsed = json.loads(line)
                    inner_str = parsed[0][2]
                    if inner_str:
                        inner_str = inner_str.replace('\\u003d', '=').replace('\\u0026', '&').replace('\\/', '/')
                        m = re.search(
                            r'https://(?:flow-content\.google/video|flow\.google\.com/asb|lh3\.googleusercontent\.com/asb)/[^"\\\s]+',
                            inner_str,
                        )
                        if m:
                            return m.group(0)
                except Exception:
                    pass
    except Exception:
        pass
    return None


async def baixar_video(page, media_id, caminho_final, params):
    sels = carregar_seletores()["selectors"]
    video_tile_sel = sels["video_tile"]
    pasta_saida = os.path.dirname(caminho_final)
    if pasta_saida:
        os.makedirs(pasta_saida, exist_ok=True)

    # 0. Caminho Ultra-Rapido via RPC direto 'as29s' (Zero navegacao de pagina, <0.5s!)
    try:
        direct_url = await obter_url_video_via_rpc_as29s(page, media_id, params)
        if direct_url:
            resp = await page.context.request.get(direct_url, timeout=60000)
            data = await resp.body()
            if len(data) > 10000:
                with open(caminho_final, "wb") as f:
                    f.write(data)
                URLS_VIDEO_BAIXADAS.add(direct_url)
                return True
    except Exception as e_rpc:
        print(f"    [!] Aviso no download RPC as29s ({media_id}): {e_rpc}")

    # 1. Caminho Deterministico Novo (Flow 2026-11): Navegar para /project/<projectId>/edit/<editId> e clicar Download -> 720p
    try:
        edit_id = EDIT_IDS_POR_MEDIA_ID.get(media_id)
        if not edit_id and media_id:
            try:
                await checar_status(page, media_id, params, "video")
                edit_id = EDIT_IDS_POR_MEDIA_ID.get(media_id)
            except Exception:
                edit_id = None

        project_id = params.get("projectId", "")
        if edit_id and project_id:
            edit_url = f"https://flow.google.com/project/{project_id}/edit/{edit_id}"
            await page.goto(edit_url, wait_until="domcontentloaded")
            await asyncio.sleep(2.0)

            v_src = None
            for _ in range(16):
                v_src = await page.evaluate("() => { const v = document.querySelector('video'); return (v && v.src) ? v.src : null; }")
                if v_src:
                    break
                await asyncio.sleep(0.5)

            if v_src:
                try:
                    resp = await page.context.request.get(v_src, timeout=60000)
                    data = await resp.body()
                    if len(data) > 10000:
                        with open(caminho_final, "wb") as f:
                            f.write(data)
                        await page.goto(f"https://flow.google.com/project/{project_id}", wait_until="domcontentloaded")
                        await asyncio.sleep(1.2)
                        if os.path.exists(caminho_final) and os.path.getsize(caminho_final) > 10000:
                            return True
                except Exception:
                    pass

                b64_data = await page.evaluate(
                    """async (u) => {
                    try {
                        let r = await fetch(u, {credentials: 'include'}).catch(() => null); if (!r || !r.ok) r = await fetch(u).catch(() => null); if (!r) return null;
                        if (!r.ok) return null;
                        const buf = await r.arrayBuffer();
                        const bytes = new Uint8Array(buf);
                        let binary = '';
                        const chunk = 0x8000;
                        for (let i = 0; i < bytes.length; i += chunk) {
                            binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
                        }
                        return btoa(binary);
                    } catch (e) {
                        return null;
                    }
                }""",
                    v_src,
                )
                if b64_data:
                    with open(caminho_final, "wb") as f:
                        f.write(base64.b64decode(b64_data))
                    await page.goto(f"https://flow.google.com/project/{project_id}", wait_until="domcontentloaded")
                    await asyncio.sleep(1.2)
                    if os.path.exists(caminho_final) and os.path.getsize(caminho_final) > 10000:
                        return True

            dl_btn = page.locator('button[aria-label="Download media"], button[aria-label*="Download"]').first
            for _ in range(15):
                if await dl_btn.count() > 0:
                    break
                await asyncio.sleep(0.5)
            if await dl_btn.count() > 0:
                await dl_btn.click()
                await asyncio.sleep(0.7)
                opt_720 = page.locator(
                    '.cdk-overlay-container button:has-text("720p"), '
                    '.cdk-overlay-container [role="menuitem"]:has-text("720p"), '
                    '.cdk-overlay-container button:has-text("Original")'
                ).first
                async with page.expect_download(timeout=60000) as dl_info:
                    if await opt_720.count() > 0:
                        await opt_720.click()
                    else:
                        await dl_btn.click()
                dl = await dl_info.value
                await dl.save_as(caminho_final)
                back_btn = page.locator('button[aria-label="Back button to go to previous page"]').first
                if await back_btn.count() > 0:
                    await back_btn.click()
                    await asyncio.sleep(1.0)
                else:
                    await page.goto(f"https://flow.google.com/project/{project_id}", wait_until="domcontentloaded")
                    await asyncio.sleep(1.5)
                if os.path.exists(caminho_final) and os.path.getsize(caminho_final) > 10000:
                    return True
    except Exception as e:
        print(f"    [!] Aviso no download via /edit/<edit_id>: {e}")
        try:
            project_id = params.get("projectId", "")
            if project_id and "/edit/" in page.url:
                await page.goto(f"https://flow.google.com/project/{project_id}", wait_until="domcontentloaded")
                await asyncio.sleep(1.5)
        except Exception:
            pass

    # 2. Fallback Classico (<video src="..."> no Grid)
    try:
        video_src = None
        for _ in range(4):
            video_src = await page.evaluate(
                """(mId) => {
                const v = document.querySelector(`video[src*="${mId}"]`);
                return v ? v.src : null;
            }""",
                media_id,
            )
            if video_src:
                break

            tile = page.locator(f'flow-grid-tile-container:has([src*="{media_id}"])').first
            if await tile.count() > 0:
                try:
                    await tile.scroll_into_view_if_needed()
                    await tile.hover(force=True)
                    await asyncio.sleep(0.8)
                    video_src = await page.evaluate(
                        """(mId) => {
                        const v = document.querySelector(`video[src*="${mId}"]`);
                        return v ? v.src : null;
                    }""",
                        media_id,
                    )
                    if video_src:
                        break
                except Exception:
                    pass

            v_tiles = page.locator(video_tile_sel)
            total_vt = await v_tiles.count()
            for idx_vt in range(min(total_vt, 8)):
                try:
                    vt = v_tiles.nth(idx_vt)
                    await vt.scroll_into_view_if_needed()
                    await vt.hover(force=True)
                    await asyncio.sleep(0.8)
                    srcs = await page.evaluate(
                        f"""(mId) => {{
                        const byId = document.querySelector(`video[src*="${{mId}}"]`);
                        if (byId && byId.src) return [byId.src];
                        return Array.from(document.querySelectorAll('{video_tile_sel} video'))
                            .map(v => v.src)
                            .filter(Boolean);
                    }}""",
                        media_id,
                    )
                    for s in srcs:
                        if media_id and media_id in s:
                            video_src = s
                            break
                    if not video_src:
                        for s in srcs:
                            if s not in URLS_VIDEO_BAIXADAS and not any(
                                mid in s for mid in [media_id] if mid
                            ):
                                pass
                    if video_src:
                        break
                except Exception:
                    pass

            if video_src:
                break
            await asyncio.sleep(1)

        if video_src:
            resp = await page.context.request.get(video_src, timeout=60000)
            data = await resp.body()
            if len(data) > 10000:
                with open(caminho_final, "wb") as f:
                    f.write(data)
                URLS_VIDEO_BAIXADAS.add(video_src)
                return True
    except Exception as e:
        print(f"    [!] Erro no download direto do video: {e}")

    return False


def _ajustar_formato_imagem(data, caminho_final):
    """O Flow entrega JPEG ou WebP; se o destino pede outra extensao (ex.: .png), converte para o arquivo
    ser o que o nome diz. Sem Pillow, ou se a conversao falhar, grava os bytes como vieram."""
    ext = os.path.splitext(caminho_final)[1].lower()
    if data[:8] == bytes.fromhex("89504e470d0a1a0a"):
        real = ".png"
    elif data[:2] == bytes.fromhex("ffd8"):
        real = ".jpg"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        real = ".webp"
    else:
        return data
    if ext == real or (ext == ".jpeg" and real == ".jpg") or ext not in (".png", ".jpg", ".jpeg", ".webp"):
        return data
    try:
        import io
        from PIL import Image
        img = Image.open(io.BytesIO(data))
        saida = io.BytesIO()
        if ext == ".png":
            img.save(saida, "PNG")
        elif ext == ".webp":
            img.save(saida, "WEBP", quality=95)
        else:
            img.convert("RGB").save(saida, "JPEG", quality=95)
        return saida.getvalue()
    except Exception as e:
        print(f"    [!] Nao converti a imagem para {ext}: {e}")
        return data


async def baixar_imagem(page, media_id, caminho_final, params):
    pasta_saida = os.path.dirname(caminho_final)
    if pasta_saida:
        os.makedirs(pasta_saida, exist_ok=True)

    try:
        img_src = URLS_IMAGEM_POR_ID.get(media_id)
        for _ in range(10):
            if img_src:
                break
            img_src = await page.evaluate(
                """(mId) => {
                const img = document.querySelector(`img[data-media-id="${mId}"], flow-image-tile img[src*="${mId}"]`);
                return img ? img.src : null;
            }""",
                media_id,
            )
            if img_src:
                break
            await asyncio.sleep(1)

        if img_src:
            # O card mostra uma previa reduzida (=s512-rw, WebP). O sufixo =s0 devolve o arquivo original.
            candidatos = [img_src]
            if re.search(r"=[swh]\d+[^/?]*$", img_src):
                candidatos.insert(0, re.sub(r"=[swh]\d+[^/?]*$", "=s0", img_src))
            data = b""
            for url in candidatos:
                try:
                    resp = await page.context.request.get(url, timeout=60000)
                    corpo = await resp.body()
                    if resp.ok and len(corpo) > 1000:
                        data = corpo
                        break
                except Exception as e:
                    print(f"    [!] Download da imagem falhou em uma das URLs: {e}")
            if data:
                data = _ajustar_formato_imagem(data, caminho_final)
                with open(caminho_final, "wb") as f:
                    f.write(data)
                return True
    except Exception as e:
        print(f"    [!] Erro no download direto da imagem: {e}")

    return False

# --- CLOUD_BATCH_4X_HOTPATCH ---
MAX_CLOUD_VIDEO_BATCH = 4


async def _batch_aware_process_single_job(daemon_self, job: dict):
    import sys as _sys
    main_mod = _sys.modules.get("__main__")
    db_save_job = getattr(main_mod, "db_save_job", lambda j: None)

    tipo_check = (job.get("tipo") or "video").lower().strip()
    is_img = tipo_check in ("image", "img", "imagem")
    if is_img:
        return await daemon_self._orig_process_single_job(job)

    # Video job: coalesce burst enqueues (0.6s) and pull up to 3 more queued video jobs for 4x parallel cloud TPU rendering
    await asyncio.sleep(0.6)
    extra = []
    queued_candidates = [
        j for j in daemon_self.jobs.values()
        if j.get("status") == "queued"
        and j.get("job_id") != job.get("job_id")
        and (j.get("tipo") or "video").lower().strip() not in ("image", "img", "imagem")
    ]
    queued_candidates.sort(key=lambda x: (int(x.get("priority", 100)), x.get("created_at", "")))
    batch = [job] + queued_candidates[: MAX_CLOUD_VIDEO_BATCH - 1]
    for bj in batch:
        bj["tipo"] = "video"
        bj["status"] = "running"
        db_save_job(bj)

    rendering_jobs = []
    try:
        async with daemon_self.browser_lock:
            page, params, logado = await daemon_self.ensure_browser_and_page(ensure_project=True)
            if not logado:
                await posicionar_janela_chrome(page, invisivel=False)
                daemon_self.invisivel = False
                for bj in batch:
                    bj["status"] = "failed"
                    bj["error"] = "Usuario nao esta logado no Google Flow."
                    db_save_job(bj)
                    ev = daemon_self.job_events.get(bj["job_id"])
                    if ev:
                        ev.set()
                return

            # Phase A: Dispatch up to 4 video jobs back-to-back to Google Flow Cloud
            for idx_b, bj in enumerate(batch):
                b_id = bj["job_id"]
                daemon_self.active_job_id = b_id
                try:
                    assinatura = (
                        "video",
                        bool(bj.get("imagem_in") or bj.get("imagem_out")),
                        bool(bj.get("ingredientes")),
                        bj.get("modelo"),
                        bj.get("proporcao"),
                        bj.get("duracao"),
                        bj.get("resolucao"),
                        bj.get("quantidade"),
                    )
                    await configurar_geracao(page, bj, daemon_self.config_padrao)
                    daemon_self.last_config_signature = assinatura

                    params = await obter_parametros_pagina(page)
                    media_id = await gerar_video(page, bj, params)
                    if not media_id:
                        await checar_atividade_incomum(page, tirar_print=True)
                        await asyncio.sleep(2.0)
                        params = await obter_parametros_pagina(page)
                        media_id = await gerar_video(page, bj, params)

                    if not media_id:
                        alerta = await checar_atividade_incomum(page, tirar_print=True)
                        if alerta and alerta.get("mensagem"):
                            raise RuntimeError(f"Google Flow exibiu alerta: {alerta['mensagem']}")
                        raise RuntimeError("Falha ao disparar geracao no Google Flow (media_id vazio).")

                    bj["media_id"] = media_id
                    bj["status"] = "rendering"
                    db_save_job(bj)
                    rendering_jobs.append(bj)
                    if idx_b + 1 < len(batch):
                        await asyncio.sleep(1.5)
                except AtividadeIncomum as e_ua:
                    msg_ua = str(e_ua)
                    for rem in batch[idx_b:]:
                        rem["status"] = "failed"
                        rem["error"] = msg_ua
                        db_save_job(rem)
                        ev_rem = daemon_self.job_events.get(rem["job_id"])
                        if ev_rem:
                            ev_rem.set()
                    break
                except Exception as e_disp:
                    bj["status"] = "failed"
                    bj["error"] = str(e_disp)
                    db_save_job(bj)
                    ev = daemon_self.job_events.get(b_id)
                    if ev:
                        ev.set()

            # Phase B: Poll all active cloud renders in parallel and download each as it completes
            for tentativa in range(50):
                if not rendering_jobs:
                    break
                await asyncio.sleep(3.5)
                params = await obter_parametros_pagina(page)
                for rj in list(rendering_jobs):
                    r_id = rj["job_id"]
                    m_id = rj["media_id"]
                    daemon_self.active_job_id = r_id
                    try:
                        pronto, _ = await checar_status(page, m_id, params, "video")
                    except Exception as e_poll:
                        rj["status"] = "failed"
                        rj["error"] = str(e_poll)
                        db_save_job(rj)
                        rendering_jobs.remove(rj)
                        ev = daemon_self.job_events.get(r_id)
                        if ev:
                            ev.set()
                        continue

                    if pronto:
                        caminho_final = daemon_self.resolver_caminho_saida(rj)
                        rj["status"] = "downloading"
                        db_save_job(rj)
                        sucesso = await baixar_video(page, m_id, caminho_final, params)
                        if sucesso and os.path.exists(caminho_final):
                            rj["file_path"] = caminho_final
                            rj["status"] = "completed"
                            rj["error"] = ""
                        else:
                            rj["status"] = "failed"
                            rj["error"] = f"Midia gerada (ID: {m_id}), mas houve falha ao baixar para {caminho_final}."
                        db_save_job(rj)
                        rendering_jobs.remove(rj)
                        ev = daemon_self.job_events.get(r_id)
                        if ev:
                            ev.set()

            # Any leftover jobs after timeout
            for rj in list(rendering_jobs):
                r_id = rj["job_id"]
                m_id = rj["media_id"]
                caminho_final = daemon_self.resolver_caminho_saida(rj)
                sucesso = False
                if sucesso and os.path.exists(caminho_final):
                    rj["file_path"] = caminho_final
                    rj["status"] = "completed"
                    rj["error"] = ""
                else:
                    rj["status"] = "failed"
                    rj["error"] = f"Timeout aguardando renderizacao/download (ID: {m_id})."
                db_save_job(rj)
                rendering_jobs.remove(rj)
                ev = daemon_self.job_events.get(r_id)
                if ev:
                    ev.set()
    finally:
        daemon_self.active_job_id = None
        for bj in batch:
            if bj.get("status") in ("running", "rendering", "downloading"):
                bj["status"] = "failed"
                bj["error"] = bj.get("error") or "Interrompido no lote de video"
                db_save_job(bj)
            ev = daemon_self.job_events.get(bj["job_id"])
            if ev:
                ev.set()


def _install_batch_hotpatch():
    import sys as _sys, types as _types
    main_mod = _sys.modules.get("__main__")
    if main_mod and hasattr(main_mod, "daemon"):
        d = getattr(main_mod, "daemon")
        if not hasattr(d, "_orig_process_single_job"):
            d._orig_process_single_job = d.process_single_job
        d.process_single_job = _types.MethodType(_batch_aware_process_single_job, d)


_install_batch_hotpatch()
