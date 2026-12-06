// glassdraw-04 界面夹具：在 Node 里装载真实前端脚本，读取向导渲染文本。
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const root = process.argv[2];
const mounted = [];

function vnode(tag, props, children) {
  return { tag: tag, props: props || {}, children: children };
}

const Vue = {
  defineComponent: function (c) {
    return c;
  },
  ref: function (v) {
    return { value: v };
  },
  onMounted: function (fn) {
    mounted.push(Promise.resolve().then(fn));
  },
  h: vnode,
  computed: function (fn) {
    return { value: fn() };
  },
};

const closedRun = {
  id: 42,
  run_code: "FR-20261206-0001",
  furnace_lane: "一号线",
  target_celsius: 1210,
  actual_peak_celsius: 1213,
  batch_status: "closed",
  draw_speed_mm_min: 18, // 纯脏列：有人绕过服务写成十八
  effective_draw_speed_mm_min: 12, // 结批快照仍是十二
  speed_version: 3,
  speed_locked: true,
  closed_at: "2026-12-06T01:00:00Z",
};
const activeRun = {
  id: 43,
  run_code: "FR-20261206-0002",
  furnace_lane: "二号线",
  target_celsius: 1215,
  actual_peak_celsius: 1216,
  batch_status: "active",
  draw_speed_mm_min: 14,
  effective_draw_speed_mm_min: 14,
  speed_version: 1,
  speed_locked: false,
};

const sandbox = {
  console: console,
  setTimeout: setTimeout,
  clearTimeout: clearTimeout,
  Promise: Promise,
  Vue: Vue,
  localStorage: {
    getItem: function () {
      return "";
    },
    setItem: function () {},
    removeItem: function () {},
  },
  fetch: function () {
    return Promise.reject(new Error("网络夹具未接"));
  },
};
sandbox.window = sandbox;
vm.createContext(sandbox);

sandbox.GlassApi = {
  furnace: {
    runs: function () {
      return Promise.resolve({ items: [closedRun, activeRun] });
    },
    validateWizard: function () {
      return Promise.resolve({ ok: true, issues: [] });
    },
    createRun: function () {
      return Promise.resolve({ run: { run_code: "FR-夹具" } });
    },
    editSpeed: function (id, speed, expectedVersion) {
      editCalls.push({ id: id, speed: speed, expectedVersion: expectedVersion });
      return Promise.resolve({ ok: true });
    },
    closeRun: function () {
      return Promise.resolve({ ok: true });
    },
  },
};
const editCalls = [];
sandbox.GlassWizard = Vue.defineComponent({
  name: "StepWizard",
  props: { steps: Array, current: Number },
  setup: function () {
    return function () {
      return null;
    };
  },
});

function load(relative) {
  const file = path.join(root, "frontend", "js", relative);
  vm.runInContext(fs.readFileSync(file, "utf8"), sandbox, { filename: file });
}

load("speed-display.js");
load("views/furnace-wizard.js");

function textOf(node) {
  if (node === null || node === undefined || node === false) return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join(" ");
  if (typeof node === "object") {
    if (typeof node.tag === "string") return textOf(node.children);
    return "";
  }
  return "";
}

async function main() {
  const comp = sandbox.GlassFurnaceWizardView;
  if (!comp || typeof comp.setup !== "function") throw new Error("向导组件未导出");
  const render = comp.setup();
  await Promise.all(mounted);
  const text = textOf(render()).replace(/\s+/g, " ");

  const model = sandbox.GlassSpeedDisplay;
  if (!model || typeof model.describeRun !== "function") throw new Error("拉速展示模型未导出");
  const closedDesc = model.describeRun(closedRun);
  const activeDesc = model.describeRun(activeRun);

  process.stdout.write(
    JSON.stringify({ text: text, closedDesc: closedDesc, activeDesc: activeDesc, editCalls: editCalls }) + "\n"
  );
}

main().catch(function (err) {
  process.stderr.write(String(err && err.stack ? err.stack : err) + "\n");
  process.exit(1);
});
