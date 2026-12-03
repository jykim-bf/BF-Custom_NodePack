const { app } = window.comfyAPI.app;

// Frontend-only node: each row is an input/output pair that becomes a Set (input connected first)
// or a Get (output connected first). Rows are resolved to direct links when the prompt is built.

const NODE_TYPE = "BF_MultiSetGet";
const MODE_ALWAYS = 0;

// graphToPrompt calls in progress; the node reports ALWAYS meanwhile so bypass or mute never drops a Get
let resolvingPrompt = 0;

const natural = (a, b) => a.localeCompare(b, undefined, { numeric: true });

function allGraphs(graph) {
	const root = graph.rootGraph ?? graph;
	return [root, ...(root.subgraphs?.values() ?? [])];
}

function parentGraph(graph) {
	const root = graph.rootGraph ?? graph;
	if (graph === root) return null;
	return allGraphs(root).find((g) => g._nodes.some((n) => n.subgraph === graph)) ?? root;
}

// A Get sees the Sets in its own graph and in every graph above it
function scopeGraphs(graph) {
	const graphs = [];
	for (let g = graph; g; g = parentGraph(g)) graphs.push(g);
	return graphs;
}

function* nodesIn(graphs) {
	for (const graph of graphs) {
		for (const node of graph._nodes) {
			if (node.type === NODE_TYPE) yield { graph, node };
		}
	}
}

function* setRows(graphs) {
	for (const { graph, node } of nodesIn(graphs)) {
		for (const [slot, row] of node.properties.rows.entries()) {
			if (row.mode === "set") yield { graph, node, slot, row };
		}
	}
}

function findSet(graph, name) {
	if (!name) return null;
	for (const entry of setRows(scopeGraphs(graph))) {
		if (entry.row.name === name) return entry;
	}
	return null;
}

// Set names are unique across the whole workflow, subgraphs included
function uniqueName(graph, wanted, stem, node, slot) {
	const taken = new Set();
	for (const e of setRows(allGraphs(graph))) {
		if (e.node !== node || e.slot !== slot) taken.add(e.row.name);
	}
	if (wanted && !taken.has(wanted)) return wanted;
	const base = wanted ? wanted.replace(/\d+$/, "") : stem;
	let n = 1;
	while (taken.has(base + n)) n++;
	return base + n;
}

function stemFor(type) {
	return type === "*" ? "value" : String(type).split(",")[0].toLowerCase();
}

function refreshAll(graph) {
	for (const { node } of nodesIn(allGraphs(graph))) node.refresh();
}

function warn(detail) {
	app.extensionManager.toast.add({ severity: "warn", summary: MultiSetGet.title, detail, life: 5000 });
}

class MultiSetGet extends LiteGraph.LGraphNode {
	static title = "BF Multi SetGet";

	constructor(title) {
		super(title);
		this.isVirtualNode = true;
		this.properties.rows = [];
		this.rowWidgets = [];
		this.addRow();
		this.refresh(true);
	}

	get mode() {
		return resolvingPrompt > 0 ? MODE_ALWAYS : super.mode;
	}

	set mode(value) {
		super.mode = value;
	}

	addRow() {
		this.addInput("input", "*");
		this.addOutput("output", "*");
		this.properties.rows.push({ mode: "", name: "" });
	}

	ensureEmptyRow() {
		if (this.properties.rows.at(-1)?.mode !== "") this.addRow();
	}

	rowType(slot) {
		return this.outputs[slot].type;
	}

	targetTypes(slot) {
		const types = [];
		for (const id of this.outputs[slot].links ?? []) {
			const link = this.graph.getLink(id);
			const type = link && this.graph.getNodeById(link.target_id)?.inputs[link.target_slot]?.type;
			if (type) types.push(type);
		}
		return types;
	}

	getChoices(slot) {
		if (!this.graph) return [];
		const accepts = this.targetTypes(slot);
		const names = [];
		for (const e of setRows(scopeGraphs(this.graph))) {
			const type = e.node.rowType(e.slot);
			if (accepts.every((t) => LiteGraph.isValidConnection(type, t))) names.push(e.row.name);
		}
		return names.sort(natural);
	}

	setOutputType(slot, type) {
		const output = this.outputs[slot];
		output.type = type;
		for (const id of [...(output.links ?? [])]) {
			const link = this.graph.getLink(id);
			if (!link) continue;
			const accepts = this.graph.getNodeById(link.target_id)?.inputs[link.target_slot]?.type;
			if (accepts && !LiteGraph.isValidConnection(type, accepts)) this.graph.removeLink(id);
			else link.type = type;
		}
	}

	// Push a Set row's type to every Get row that reads it
	updateGets(name, type) {
		for (const { node } of nodesIn(allGraphs(this.graph))) {
			for (const [slot, row] of node.properties.rows.entries()) {
				if (row.mode === "get" && row.name === name) node.setOutputType(slot, type);
			}
		}
	}

	renameSet(slot, value) {
		const row = this.properties.rows[slot];
		const oldName = row.name;
		row.name = uniqueName(this.graph, String(value).trim(), stemFor(this.rowType(slot)), this, slot);
		this.rowWidgets[slot].value = row.name;
		for (const { node } of nodesIn(allGraphs(this.graph))) {
			for (const [i, r] of node.properties.rows.entries()) {
				if (r.mode !== "get" || r.name !== oldName) continue;
				r.name = row.name;
				node.rowWidgets[i].value = r.name;
			}
		}
		refreshAll(this.graph);
	}

	selectGet(slot, name) {
		const row = this.properties.rows[slot];
		row.name = name;
		const set = findSet(this.graph, name);
		if (set) this.setOutputType(slot, set.node.rowType(set.slot));
		this.refresh();
	}

	onConnectInput(slot) {
		return this.properties.rows[slot]?.mode !== "get";
	}

	onConnectionsChange(type, slot, connected, link) {
		if (app.configuringGraph || !this.graph) return;
		const row = this.properties.rows[slot];
		if (!row) return;
		if (!connected) {
			setTimeout(() => this.pruneRows(), 0);
			return;
		}
		if (!link) return;
		const resolved = link.resolve(this.graph);
		if (type === LiteGraph.INPUT) {
			const sourceType = (resolved?.output ?? resolved?.subgraphInput)?.type ?? link.type;
			if (row.mode === "") {
				row.mode = "set";
				row.name = uniqueName(this.graph, "", stemFor(sourceType), this, slot);
			}
			this.setOutputType(slot, sourceType);
			this.updateGets(row.name, sourceType);
		} else if (row.mode === "") {
			row.mode = "get";
			row.name = this.getChoices(slot)[0] ?? "";
			const set = findSet(this.graph, row.name);
			const accepts = (resolved?.input ?? resolved?.subgraphOutput)?.type ?? "*";
			this.setOutputType(slot, set ? set.node.rowType(set.slot) : accepts);
		} else {
			return;
		}
		this.ensureEmptyRow();
		this.refresh(true);
		refreshAll(this.graph);
	}

	// Drop rows that lost their connection; a deferred check so replacing a link does not remove its row
	pruneRows() {
		if (!this.graph) return;
		const rows = this.properties.rows;
		let changed = false;
		for (let i = rows.length - 1; i >= 0; i--) {
			const row = rows[i];
			if (!row.mode) continue;
			const used = row.mode === "set" ? this.inputs[i].link != null : this.outputs[i].links?.length > 0;
			if (used) continue;
			this.removeInput(i);
			this.removeOutput(i);
			rows.splice(i, 1);
			changed = true;
		}
		while (rows.length > 1 && rows.at(-1).mode === "" && rows.at(-2).mode === "") {
			this.removeInput(rows.length - 1);
			this.removeOutput(rows.length - 1);
			rows.pop();
			changed = true;
		}
		if (!changed) return;
		this.ensureEmptyRow();
		this.refresh(true);
		refreshAll(this.graph);
	}

	refresh(rebuild) {
		for (const [i, row] of this.properties.rows.entries()) {
			const input = this.inputs[i];
			const output = this.outputs[i];
			input.name = `input${i + 1}`;
			output.name = `output${i + 1}`;
			if (row.mode === "set") {
				input.label = row.name;
				output.label = row.name;
			} else if (row.mode === "get") {
				input.label = " ";
				output.label = !row.name ? "(select)" : this.graph && !findSet(this.graph, row.name) ? `${row.name} (missing)` : row.name;
			} else {
				input.label = input.name;
				output.label = output.name;
			}
		}
		if (rebuild) this.rebuildWidgets();
		const size = this.computeSize();
		this.setSize([Math.max(this.size[0], size[0]), size[1]]);
		this.setDirtyCanvas(true, true);
	}

	rebuildWidgets() {
		for (const w of [...(this.widgets ?? [])]) this.removeWidget(w);
		this.rowWidgets = this.properties.rows.map((row, i) => {
			if (row.mode === "set") {
				return this.addWidget("text", `set ${i + 1}`, row.name, (v) => this.renameSet(i, v));
			}
			if (row.mode === "get") {
				const node = this;
				const options = { get values() { return node.getChoices(i); } };
				return this.addWidget("combo", `get ${i + 1}`, row.name, (v) => this.selectGet(i, v), options);
			}
			return null;
		});
	}

	onConfigure() {
		this.refresh(true);
	}

	// Pasted or cloned rows: give copied Sets fresh names, then drop rows whose links did not come along
	onAdded() {
		if (app.configuringGraph) return;
		setTimeout(() => {
			if (!this.graph) return;
			for (const [i, row] of this.properties.rows.entries()) {
				if (row.mode === "set") row.name = uniqueName(this.graph, row.name, stemFor(this.rowType(i)), this, i);
			}
			this.refresh(true);
			this.pruneRows();
		}, 0);
	}

	getInputLink(slot) {
		const row = this.properties.rows[slot];
		if (row?.mode !== "get") return super.getInputLink(slot);
		const set = findSet(this.graph, row.name);
		if (!set) {
			if (resolvingPrompt > 0) warn(row.name ? `No Set named "${row.name}" for ${this.title} get ${slot + 1}` : `${this.title} get ${slot + 1} has no Set selected`);
			return null;
		}
		// Sets in a parent graph are resolved by resolveVirtualOutput
		if (set.graph !== this.graph) return null;
		return this.graph.getLink(set.node.inputs[set.slot].link);
	}

	resolveVirtualOutput(slot) {
		const row = this.properties.rows[slot];
		if (row?.mode !== "get") return;
		const set = findSet(this.graph, row.name);
		if (!set || set.graph === this.graph) return;
		const link = set.graph.getLink(set.node.inputs[set.slot].link);
		const node = link && set.graph.getNodeById(link.origin_id);
		return node ? { node, slot: link.origin_slot } : undefined;
	}
}

app.registerExtension({
	name: "BF.MultiSetGet",
	registerCustomNodes() {
		LiteGraph.registerNodeType(NODE_TYPE, MultiSetGet);
	},
	// Frontend-only nodes get a placeholder def (type id as name, __frontend_only__ category);
	// list it like the pack's backend nodes instead. The pack folder comes from /extensions/<folder>/...
	beforeRegisterVueAppNodeDefs(defs) {
		const def = defs.find((d) => d.name === NODE_TYPE);
		if (!def) return;
		def.display_name = MultiSetGet.title;
		def.category = "BF/utils";
		def.description = "Set and get many values from one node without wires across the graph.";
		def.python_module = `custom_nodes.${decodeURIComponent(new URL(import.meta.url).pathname.split("/")[2])}`;
	},
	setup() {
		const graphToPrompt = app.graphToPrompt.bind(app);
		app.graphToPrompt = async (...args) => {
			resolvingPrompt++;
			try {
				return await graphToPrompt(...args);
			} finally {
				resolvingPrompt--;
			}
		};
	},
});
