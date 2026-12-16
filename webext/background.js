/* EasyWinWork 웹 어댑터 확장 — 서비스 워커.
 *
 * 하는 일: Native Messaging 호스트(com.easywinwork.host)에 연결해 두고, 워커가 보내는 명령을 탭에서 실행해 답한다.
 *   tabs · activate · navigate · snapshot · text · fill · select · check · click · press · screenshot · ping
 * 안전 판단(승인·위험 동작·비밀번호 칸 거절)은 워커가 한다. 이 확장은 명령을 그대로 실행하고, 비밀번호 칸은 한 번 더 거절한다(page_agent.js).
 * 방식: chrome.scripting으로 page_agent.js를 탭에 주입(디버깅 안내 막대가 뜨지 않는다). 메시지 형식은 src/easywinwork/web/protocol.py.
 */
const HOST = "com.easywinwork.host";
const EXT_VERSION = chrome.runtime.getManifest().version;
const PAGE_CMDS = new Set(["snapshot", "text", "fill", "select", "check", "click", "press", "insert_rich", "focus_info", "type_sim", "mouse_sim", "view_info", "blocks", "delete_block", "paste_image", "replace_text", "outline", "read_blocks", "file_info", "fetch_file", "pic_original", "edit_backup", "edit_restore", "insert_check", "insert_keys"]);
let port = null;
let retryMs = 1000;

function connect() {
  if (port) return;
  try {
    port = chrome.runtime.connectNative(HOST);
  } catch (e) {
    port = null;
    return schedule();
  }
  port.onMessage.addListener(onMessage);
  port.onDisconnect.addListener(() => {
    port = null; // 호스트가 없거나(등록 안 됨) 닫힘: 천천히 다시 시도
    schedule();
  });
  retryMs = 1000;
  port.postMessage({ type: "hello", version: 1, browser: navigator.userAgent.includes("Edg/") ? "edge" : "chrome", ext_version: EXT_VERSION });
}

function schedule() {
  setTimeout(connect, retryMs);
  retryMs = Math.min(retryMs * 2, 30000);
}

async function activeTabId() {
  const [t] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  return t ? t.id : null;
}

async function runInPage(tabId, cmd, args) {
  await chrome.scripting.executeScript({ target: { tabId }, files: ["page_agent.js"] });
  const [r] = await chrome.scripting.executeScript({
    target: { tabId },
    func: (c, a) => globalThis.__eww[c](a),
    args: [cmd, args],
  });
  return r ? r.result : { ok: false, error: { code: "no_result", message: "페이지에서 결과를 받지 못했습니다(주입할 수 없는 페이지일 수 있음)." } };
}

const HANDLERS = {
  async ping() { return { pong: true, version: EXT_VERSION }; },
  async tabs() {
    const tabs = await chrome.tabs.query({});
    return { tabs: tabs.map((t) => ({ id: t.id, title: t.title || "", url: t.url || "", active: !!t.active, windowId: t.windowId })) };
  },
  async activate(a) {
    const t = await chrome.tabs.update(a.tab, { active: true });
    await chrome.windows.update(t.windowId, { focused: false }).catch(() => {});
    return {};
  },
  async navigate(a) {
    if (!/^https?:\/\//i.test(String(a.url))) throw Object.assign(new Error("http·https 주소만 열 수 있습니다."), { code: "bad_url" });
    const tab = a.tab ?? (await activeTabId());
    await chrome.tabs.update(tab, { url: a.url });
    return { ok: true, url: a.url };
  },
  async screenshot(a) {
    const t = await chrome.tabs.get(a.tab ?? (await activeTabId()));
    if (!t.active) throw Object.assign(new Error("그 탭이 앞에 보이는 상태여야 캡처할 수 있습니다."), { code: "tab_not_visible" });
    const url = await chrome.tabs.captureVisibleTab(t.windowId, { format: "png" });
    return { png_base64: url.split(",")[1], w: t.width, h: t.height };
  },
};

async function handle(msg) {
  const { id, cmd } = msg;
  const args = msg.args || {};
  try {
    let result;
    if (PAGE_CMDS.has(cmd)) {
      const tab = args.tab ?? (await activeTabId());
      if (tab == null) throw Object.assign(new Error("열린 탭이 없습니다."), { code: "no_tab" });
      const { tab: _drop, ...rest } = args;
      result = await runInPage(tab, cmd, rest);
    } else if (HANDLERS[cmd]) {
      result = await HANDLERS[cmd](args);
    } else {
      throw Object.assign(new Error("지원하지 않는 명령: " + cmd), { code: "unsupported" });
    }
    return { type: "response", id, ok: true, result };
  } catch (e) {
    return { type: "response", id, ok: false, error: { code: e.code || "extension_error", message: String((e && e.message) || e) } };
  }
}

function onMessage(msg) {
  if (!msg || msg.type !== "request") return;
  handle(msg).then((r) => { try { port && port.postMessage(r); } catch (e) { /* 연결이 끊김 */ } });
}

chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
chrome.alarms.create("eww-keepalive", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(() => { if (!port) connect(); });
connect();
