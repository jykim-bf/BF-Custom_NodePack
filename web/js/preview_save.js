const { app } = window.comfyAPI.app;
const { api } = window.comfyAPI.api;

// BF_PreviewSave / BF_PreviewSaveVideo / BF_PreviewSaveAudio: the Approve Save button copies the last previewed
// files to the output folder. It stays disabled until a preview arrives, after saving, and once the preview files are gone.
// Switching workflow tabs or opening a queue item recreates the nodes and restores their previews without onExecuted,
// so the button state is rebuilt from the restored outputs.

// what a batch is counted in on the button
const NODES = { BF_PreviewSave: "images", BF_PreviewSaveVideo: "videos", BF_PreviewSaveAudio: "files" };
const APPROVE = "✅ Approve Save";

// nodes with an unsaved preview, rechecked when the server comes back
const pending = new Set();
// previews approved in this session, so a restored preview isn't offered for saving twice
const saved = new Set();

const fileKey = ({ subfolder, filename }) => `${subfolder}/${filename}`;

// output keys are node ids, or "subgraph uuid:node id" for nodes inside subgraphs
function nodeByLocator(locator) {
	const [uuid, id] = locator.includes(":") ? locator.split(":") : [null, locator];
	const graph = uuid ? app.rootGraph.subgraphs.get(uuid) : app.rootGraph;
	return graph?.getNodeById(id);
}

async function previewExists(file) {
	const params = new URLSearchParams({ filename: file.filename, subfolder: file.subfolder, type: "temp" });
	return (await api.fetchApi(`/view?${params}`, { method: "HEAD" })).ok;
}

function showPreview(node, output) {
	node.preview = { images: output.images ?? output.audio, filename_prefix: output.filename_prefix[0] };
	pending.add(node);
	setButton(node, approveLabel(node), false);
}

function addApproveButton(node) {
	const button = node.addWidget("button", "approve_save", null, () => approve(node), { serialize: false });
	button.serialize = false;
	node.approveButton = button;
	setButton(node, APPROVE, true);
}

function setButton(node, label, disabled) {
	node.approveButton.label = label;
	node.approveButton.disabled = disabled;
	node.setDirtyCanvas(true, true);
}

function closePreview(node, label) {
	node.preview = null;
	pending.delete(node);
	setButton(node, label, true);
}

async function approve(node) {
	if (!node.preview) return;
	setButton(node, "Saving…", true);
	const response = await api.fetchApi("/bf/approve_save", {
		method: "POST",
		headers: { "Content-Type": "application/json" },
		body: JSON.stringify(node.preview),
	});
	const result = await response.json();
	if (response.ok) {
		const files = result.images;
		saved.add(fileKey(node.preview.images[0]));
		closePreview(node, files.length === 1 ? `✓ Saved: ${files[0].filename}` : `✓ Saved ${files.length} ${NODES[node.type]}`);
		return;
	}
	app.extensionManager.toast.add({ severity: "warn", summary: node.title, detail: result.error, life: 5000 });
	if (response.status === 404) closePreview(node, "Preview files are gone");
	else setButton(node, approveLabel(node), false);
}

function approveLabel(node) {
	const count = node.preview.images.length;
	return count === 1 ? APPROVE : `${APPROVE} (${count} ${NODES[node.type]})`;
}

app.registerExtension({
	name: "BF.PreviewSave",
	beforeRegisterNodeDef(nodeType, nodeData) {
		if (!(nodeData.name in NODES)) return;
		// the frontend's own audio player widget, as Preview Audio uses
		if (nodeData.name === "BF_PreviewSaveAudio") nodeData.input.required.audioUI = ["AUDIO_UI", {}];
		const onNodeCreated = nodeType.prototype.onNodeCreated;
		nodeType.prototype.onNodeCreated = function () {
			const result = onNodeCreated?.apply(this, arguments);
			addApproveButton(this);
			return result;
		};
		const onExecuted = nodeType.prototype.onExecuted;
		nodeType.prototype.onExecuted = function (output) {
			const result = onExecuted?.apply(this, arguments);
			showPreview(this, output);
			return result;
		};
		const onRemoved = nodeType.prototype.onRemoved;
		nodeType.prototype.onRemoved = function () {
			pending.delete(this);
			return onRemoved?.apply(this, arguments);
		};
	},
	setup() {
		// ComfyUI clears the temp folder when it starts, so a restart leaves nothing to approve
		api.addEventListener("reconnected", async () => {
			for (const node of [...pending]) {
				if (!(await previewExists(node.preview.images[0]))) closePreview(node, "Preview files are gone");
			}
		});
	},
	async onNodeOutputsUpdated(outputs) {
		for (const [locator, output] of Object.entries(outputs)) {
			const node = nodeByLocator(locator);
			const file = (output.images ?? output.audio)?.[0];
			if (!(node?.type in NODES) || !output.filename_prefix || !file) continue;
			if (saved.has(fileKey(file))) setButton(node, "✓ Saved", true);
			else if (await previewExists(file)) showPreview(node, output);
			else setButton(node, "Preview files are gone", true);
		}
	},
});
