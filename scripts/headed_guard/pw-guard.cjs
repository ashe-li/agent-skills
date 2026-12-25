'use strict';
// pw-guard: loaded into every node process of a Claude Code session through
// NODE_OPTIONS (`--require`). On macOS it makes Playwright start headless even
// when a script asks for a window, and refuses to start an automation Chrome
// through child_process. The Bash hook (headed_browser_guard.py) cannot see
// either, because they happen inside a script.
//
// HEADED_OK="<reason>" in front of the command turns it off for that command.
// It must never break an unrelated node process: every step is wrapped, and
// nothing is patched outside macOS.

const enabled = (process.platform === 'darwin' || process.env.HEADED_GUARD_FORCE) && !process.env.HEADED_OK;

const say = msg => { try { process.stderr.write(`[pw-guard] ${msg}\n`); } catch {} };

function patchPlaywright(pw) {
  for (const name of ['chromium', 'firefox', 'webkit']) {
    const type = pw[name];
    if (!type || typeof type.launch !== 'function') continue;
    const proto = Object.getPrototypeOf(type);
    if (!Object.prototype.hasOwnProperty.call(proto, 'launch') || proto.__headedGuard) continue;
    Object.defineProperty(proto, '__headedGuard', { value: true });
    for (const [method, index] of [['launch', 0], ['launchServer', 0], ['launchPersistentContext', 1]]) {
      const original = proto[method];
      if (typeof original !== 'function') continue;
      proto[method] = async function (...args) {
        const given = args[index] || {};
        const defaults = (this._playwright && this._playwright._defaultLaunchOptions) || {};
        const merged = { ...defaults, ...given };
        if (merged.headless !== false && !merged.devtools) return original.apply(this, args);
        say('已把有畫面的啟動改成 headless；要開視窗需使用者同意並設 HEADED_OK="<理由>"');
        const options = { ...given, headless: true, devtools: false };
        const plain = [...args];
        plain[index] = options;
        // The full Chromium in new headless mode is closest to the window the
        // script asked for. Old Playwright versions do not know this channel.
        if (this.name() !== 'chromium' || merged.channel || merged.executablePath) return original.apply(this, plain);
        const full = [...args];
        full[index] = { ...options, channel: 'chromium' };
        try {
          return await original.apply(this, full);
        } catch (error) {
          if (!/channel|Executable doesn't exist|is not found at/i.test(String(error && error.message))) throw error;
          return original.apply(this, plain);
        }
      };
    }
  }
}

function patchLoader() {
  const Module = require('module');
  const load = Module._load;
  const seen = new WeakSet();
  Module._load = function (request, ...rest) {
    const exported = load.call(this, request, ...rest);
    try {
      if (typeof request === 'string' && /playwright|^\.{1,2}\//.test(request) && exported
          && typeof exported === 'object' && !seen.has(exported)) {
        const type = Object.getOwnPropertyDescriptor(exported, 'chromium') || 'chromium' in exported;
        if (type && exported.chromium && typeof exported.chromium.launchPersistentContext === 'function') {
          seen.add(exported);
          patchPlaywright(exported);
        }
      }
    } catch {}
    return exported;
  };
}

function opensAutomationChrome(file, args) {
  const name = String(file).split('/').pop();
  const list = (Array.isArray(args) ? args : []).map(String);
  const all = list.join(' ');
  const chrome = /google chrome|chromium|chrome for testing/i;
  const cut = list.indexOf('--args');
  const app = (cut < 0 ? list : list.slice(0, cut)).join(' ');
  if (!(name === 'open' ? chrome.test(app) : chrome.test(name))) return false;
  if (/--headless/.test(all)) return false;
  if (/\/\.agent-chrome-profile\/?(\s|$)/.test(all) && /--remote-debugging-port=9222(\s|$)/.test(all)) return false;
  return (name === 'open' && /chromium|chrome for testing/i.test(app))
    || /--remote-debugging-(port|pipe)|--user-data-dir/.test(all);
}

// Playwright MCP bundles its own copy of Playwright, so patchPlaywright never
// sees it. Its browser start still passes here, with Playwright's own profile.
function headlessPlaywrightArgs(file, args) {
  if (!Array.isArray(args) || !/chrom|msedge/i.test(String(file).split('/').pop())) return null;
  const all = args.join(' ');
  if (!all.includes('--remote-debugging-pipe') || /--headless/.test(all)) return null;
  if (!/playwright|ms-playwright/.test(all)) return null;
  say('已把有畫面的啟動改成 headless；要開視窗需使用者同意並設 HEADED_OK="<理由>"');
  return ['--headless=new', '--hide-scrollbars', '--mute-audio', ...args];
}

function patchChildProcess() {
  const cp = require('child_process');
  for (const method of ['spawn', 'spawnSync', 'execFile', 'execFileSync']) {
    const original = cp[method];
    cp[method] = function (file, args, ...rest) {
      let blocked = false;
      try { args = headlessPlaywrightArgs(file, args) || args; } catch {}
      try { blocked = opensAutomationChrome(file, args); } catch {}
      if (blocked) {
        throw new Error('[pw-guard] 已擋下：腳本啟動有畫面的自動化 Chrome。改用 headless，或接既有的 9222；'
          + '要開視窗需使用者同意並設 HEADED_OK="<理由>"');
      }
      return original.call(this, file, args, ...rest);
    };
    // Keep util.promisify(execFile) returning { stdout, stderr }.
    for (const key of Object.getOwnPropertySymbols(original)) {
      Object.defineProperty(cp[method], key, Object.getOwnPropertyDescriptor(original, key));
    }
  }
  require('module').syncBuiltinESMExports();
}

if (enabled) {
  try { patchLoader(); } catch {}
  try { patchChildProcess(); } catch {}
}
