import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

// Global switch, see parallel.py. Not a node widget: a widget counts towards the cache and would rerun paid nodes.
const ID = "Maybaum.Parallel";

function report(enabled) {
    api.fetchApi("/maybaum/parallel", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled }) })
        .catch((e) => console.warn("Maybaum: could not send the parallel setting", e));
}

app.registerExtension({
    name: "Maybaum.Parallel",
    settings: [
        {
            id: ID,
            category: ["Maybaum", "Execution", "Parallel"],
            name: "Run API nodes in parallel",
            tooltip: "On: the OpenRouter and fal nodes of one workflow run at the same time. Off: one after another. Queue entries always run one after another.",
            type: "boolean",
            defaultValue: true,
            // Also called once on load with the saved value.
            onChange: (value) => report(value !== false),
        },
    ],
    setup() {
        // After a server restart the setting is back to its default there.
        api.addEventListener("reconnected", () => report(app.extensionManager.setting.get(ID) !== false));
    },
});
