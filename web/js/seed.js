const { app } = window.comfyAPI.app;
const { api } = window.comfyAPI.api;

// BF_Seed buttons: -1 means a new random seed on every queue. The seed actually queued replaces -1 in
// both the prompt and the saved workflow, and the last few queued seeds are kept as buttons.

const NODE_TYPE = "BF_Seed";
const RANDOM = -1;
const HISTORY_SIZE = 5;
const RANDOM_MAX = 2 ** 50;

const randomSeed = () => Math.floor(Math.random() * RANDOM_MAX);

// Execution ids are node ids joined by ":" through subgraph nodes
function nodeByExecutionId(id) {
	let graph = app.graph;
	let node = null;
	for (const part of String(id).split(":")) {
		node = graph?.getNodeById(part);
		graph = node?.subgraph;
	}
	return node;
}

function savedNode(workflow, id) {
	const parts = String(id).split(":");
	const nodeId = parts.pop();
	const nodes = parts.length
		? workflow.definitions?.subgraphs?.find((s) => s.id === nodeByExecutionId(parts.join(":"))?.subgraph?.id)?.nodes
		: workflow.nodes;
	return nodes?.find((n) => String(n.id) === nodeId);
}

function addButtons(node) {
	node.properties.history ??= [];
	const seed = node.widgets.find((w) => w.name === "seed");
	const setSeed = (value) => {
		seed.value = value;
		node.setDirtyCanvas(true, true);
	};
	const button = (name, label, onClick) => {
		const w = node.addWidget("button", name, null, onClick, { serialize: false });
		w.label = label;
		w.serialize = false;
		return w;
	};
	button("randomize", "🎲 Randomize Each Time", () => setSeed(RANDOM));
	button("new_fixed", "🎲 New Fixed Random", () => setSeed(randomSeed()));
	const historyButtons = Array.from({ length: HISTORY_SIZE }, (_, i) => button(`history_${i + 1}`, "", () => setSeed(node.properties.history[i])));

	node.showHistory = () => {
		for (const [i, w] of historyButtons.entries()) {
			const value = node.properties.history[i];
			w.hidden = value == null;
			w.label = `♻️ ${value}`;
		}
		node.setSize([node.size[0], node.computeSize()[1]]);
		node.setDirtyCanvas(true, true);
	};
	node.rememberSeed = (value) => {
		node.properties.history = [value, ...node.properties.history.filter((v) => v !== value)].slice(0, HISTORY_SIZE);
		node.showHistory();
	};
	node.showHistory();
}

app.registerExtension({
	name: "BF.Seed",
	beforeRegisterNodeDef(nodeType, nodeData) {
		if (nodeData.name !== NODE_TYPE) return;
		const onNodeCreated = nodeType.prototype.onNodeCreated;
		nodeType.prototype.onNodeCreated = function () {
			const result = onNodeCreated?.apply(this, arguments);
			addButtons(this);
			return result;
		};
		const onConfigure = nodeType.prototype.onConfigure;
		nodeType.prototype.onConfigure = function () {
			const result = onConfigure?.apply(this, arguments);
			this.showHistory();
			return result;
		};
	},
	setup() {
		const queuePrompt = api.queuePrompt.bind(api);
		api.queuePrompt = async (number, data, ...rest) => {
			for (const [id, entry] of Object.entries(data.output)) {
				if (entry.class_type !== NODE_TYPE || typeof entry.inputs.seed !== "number") continue;
				if (entry.inputs.seed === RANDOM) {
					entry.inputs.seed = randomSeed();
					const saved = savedNode(data.workflow, id);
					if (saved) saved.widgets_values[0] = entry.inputs.seed;
				}
				nodeByExecutionId(id)?.rememberSeed(entry.inputs.seed);
			}
			return queuePrompt(number, data, ...rest);
		};
	},
});
