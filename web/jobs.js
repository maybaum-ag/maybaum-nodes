import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

// Sidebar «Maybaum Jobs» for the background jobs of the Submit nodes, see jobs.py.
// Also fills the job list of «Maybaum Fetch Video» and reports the setting «Max parallel jobs».
const LIMIT_ID = "Maybaum.JobLimit";
const FETCH_NODE = "MaybaumFetchVideo";
const ACTIVE = ["queued", "running", "waiting_key"];
const STATUS = {
    queued: "Queued",
    running: "Running",
    waiting_key: "Waiting for key",
    done: "Done",
    failed: "Failed",
    cancelled: "Cancelled",
    aborted: "Aborted",
};
const COLORS = { running: "#3b82f6", queued: "#888", waiting_key: "#d97706", done: "#35553a", failed: "#b91c1c", cancelled: "#666", aborted: "#666" };

const STYLE = `
.maybaum-jobs { display: flex; flex-direction: column; gap: 8px; padding: 10px; font-size: 13px; height: 100%; overflow-y: auto; }
.maybaum-jobs h3 { margin: 0 0 4px; font-size: 15px; }
.maybaum-jobs .empty { opacity: 0.6; font-size: 12px; }
.maybaum-job { border: 1px solid var(--border-color); border-radius: 6px; padding: 8px; display: flex; flex-direction: column; gap: 4px; background: var(--comfy-input-bg); }
.maybaum-job .head { display: flex; gap: 6px; align-items: baseline; }
.maybaum-job .pill { color: #fff; border-radius: 4px; padding: 1px 6px; font-size: 11px; white-space: nowrap; }
.maybaum-job .label { word-break: break-word; }
.maybaum-job .meta, .maybaum-job .error { font-size: 12px; opacity: 0.75; word-break: break-word; white-space: pre-wrap; }
.maybaum-job .error { opacity: 1; color: #f87171; }
.maybaum-job .actions { display: flex; gap: 6px; flex-wrap: wrap; }
.maybaum-job button { background: var(--comfy-menu-bg); color: var(--input-text); border: 1px solid var(--border-color); border-radius: 4px; padding: 3px 8px; cursor: pointer; font-size: 12px; }
.maybaum-job video { width: 100%; border-radius: 4px; }
`;

const jobs = new Map();
const elements = new Map();
let list = null;

function sorted() {
    return [...jobs.values()].sort((a, b) => b.created - a.created);
}

function duration(job) {
    if (!job.started) return "";
    const seconds = Math.max(0, Math.round((job.finished ?? Date.now() / 1000) - job.started));
    return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

function previewUrl(job) {
    return api.apiURL(`/view?filename=${encodeURIComponent(job.file)}&subfolder=maybaum&type=output`);
}

function button(text, onClick) {
    const b = document.createElement("button");
    b.textContent = text;
    b.addEventListener("click", onClick);
    return b;
}

function addFetchNode(job) {
    const node = LiteGraph.createNode(FETCH_NODE);
    if (!node) return;
    const area = app.canvas.visible_area;
    if (area) node.pos = [area[0] + area[2] / 2 - node.size[0] / 2, area[1] + area[3] / 2 - node.size[1] / 2];
    app.graph.add(node);
    const widget = node.widgets?.find((w) => w.name === "job");
    if (widget) widget.value = job.label;
    app.graph.setDirtyCanvas(true, true);
}

function renderJob(job) {
    let el = elements.get(job.id);
    if (!el) {
        el = document.createElement("div");
        el.className = "maybaum-job";
        el.innerHTML = `<div class="head"><span class="pill"></span><span class="label"></span></div><div class="meta"></div><div class="error"></div><div class="actions"></div><div class="preview"></div>`;
        elements.set(job.id, el);
    }
    const pill = el.querySelector(".pill");
    pill.textContent = STATUS[job.status] ?? job.status;
    pill.style.background = COLORS[job.status] ?? "#666";
    el.querySelector(".label").textContent = job.label;
    updateMeta(el, job);
    const error = el.querySelector(".error");
    error.textContent = job.error || "";
    error.style.display = job.error ? "" : "none";
    const actions = el.querySelector(".actions");
    actions.replaceChildren();
    if (ACTIVE.includes(job.status)) {
        actions.append(button("Cancel", () => api.fetchApi(`/maybaum/jobs/${job.id}/cancel`, { method: "POST" })));
    }
    if (job.status === "done") {
        actions.append(button("Add Fetch node", () => addFetchNode(job)));
        actions.append(button("Preview", () => {
            const preview = el.querySelector(".preview");
            if (preview.firstChild) return preview.replaceChildren();
            const video = document.createElement("video");
            video.src = previewUrl(job);
            video.controls = true;
            preview.append(video);
        }));
    }
    if (!ACTIVE.includes(job.status)) {
        actions.append(button("Remove", () => api.fetchApi(`/maybaum/jobs/${job.id}`, { method: "DELETE" })));
    }
    return el;
}

function updateMeta(el, job) {
    const parts = [job.node.replace(/^Maybaum/, "").replace(/Submit$/, ""), `alias ${job.alias}`];
    const time = duration(job);
    if (time) parts.push(time);
    if (job.cost) parts.push(job.cost);
    el.querySelector(".meta").textContent = parts.join(" · ");
}

function renderList() {
    if (!list) return;
    const items = sorted();
    const head = document.createElement("h3");
    head.textContent = "Maybaum Jobs";
    const children = [head];
    if (!items.length) {
        const empty = document.createElement("div");
        empty.className = "empty";
        empty.textContent = "No jobs yet. Run a Submit node, e.g. «fal Video (Submit)».";
        children.push(empty);
    }
    for (const job of items) children.push(renderJob(job));
    list.replaceChildren(...children);
}

function fillFetchNode(node) {
    const widget = node.widgets?.find((w) => w.name === "job");
    if (!widget) return;
    widget.options.values = sorted().filter((j) => j.status === "done").map((j) => j.label);
    // A new node starts with the newest finished job. A saved choice stays, even if it is gone.
    if (!widget.value && widget.options.values.length) widget.value = widget.options.values[0];
}

// Fetch nodes of the workflow, also inside subgraphs.
function allNodes() {
    const root = app.rootGraph ?? app.graph;
    const nodes = [...(root?.nodes ?? [])];
    for (const subgraph of root?.subgraphs?.values?.() ?? []) nodes.push(...(subgraph.nodes ?? []));
    return nodes;
}

function updateFetchNodes() {
    for (const node of allNodes()) {
        if (node.comfyClass !== FETCH_NODE) continue;
        fillFetchNode(node);
        node.setDirtyCanvas(true, true);
    }
}

function changed() {
    renderList();
    updateFetchNodes();
}

async function loadJobs() {
    const res = await api.fetchApi("/maybaum/jobs");
    if (!res.ok) return;
    jobs.clear();
    for (const job of await res.json()) jobs.set(job.id, job);
    changed();
}

function onJob(job) {
    if (job.removed) {
        jobs.delete(job.id);
        elements.delete(job.id);
        return changed();
    }
    const before = jobs.get(job.id)?.status;
    jobs.set(job.id, job);
    changed();
    if (before === job.status) return;
    if (job.status === "done") {
        app.extensionManager.toast.add({ severity: "success", summary: "Maybaum job done", detail: job.label, life: 6000 });
    } else if (job.status === "failed") {
        app.extensionManager.toast.add({ severity: "error", summary: "Maybaum job failed", detail: `${job.label}\n${job.error}`, life: 10000 });
    }
}

function reportLimit(value) {
    api.fetchApi("/maybaum/jobs/limit", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ limit: value }) })
        .catch((e) => console.warn("Maybaum: could not send the job limit", e));
}

app.registerExtension({
    name: "Maybaum.Jobs",
    settings: [
        {
            id: LIMIT_ID,
            category: ["Maybaum", "Execution", "Job limit"],
            name: "Max parallel jobs",
            tooltip: "How many background jobs of the Submit nodes run at the same time. Others wait in the «Maybaum Jobs» sidebar.",
            type: "number",
            attrs: { min: 1, max: 16, step: 1 },
            defaultValue: 4,
            onChange: (value) => reportLimit(value ?? 4),
        },
    ],
    setup() {
        const style = document.createElement("style");
        style.textContent = STYLE;
        document.head.append(style);
        app.extensionManager.registerSidebarTab({
            id: "maybaum-jobs",
            icon: "pi pi-list",
            title: "Maybaum Jobs",
            tooltip: "Maybaum Jobs",
            label: "Jobs",
            type: "custom",
            render: (container) => {
                list = document.createElement("div");
                list.className = "maybaum-jobs";
                container.replaceChildren(list);
                renderList();
            },
        });
        api.addEventListener("maybaum.job", (e) => onJob(e.detail));
        // After a server restart: the job list may have changed, the limit is back to its default there.
        api.addEventListener("reconnected", () => {
            loadJobs();
            reportLimit(app.extensionManager.setting.get(LIMIT_ID) ?? 4);
        });
        // Running times tick without redrawing, so an open preview keeps playing.
        setInterval(() => {
            for (const job of jobs.values()) {
                if (job.status === "running" && elements.has(job.id)) updateMeta(elements.get(job.id), job);
            }
        }, 1000);
        loadJobs();
    },
    nodeCreated(node) {
        // Runs before the node is in the graph, so fill this node directly.
        if (node.comfyClass === FETCH_NODE) fillFetchNode(node);
    },
});
