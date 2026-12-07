const { app } = window.comfyAPI.app;
const { api } = window.comfyAPI.api;

// BF_LoadImage: Choose Image opens a file dialog on the ComfyUI machine and puts the full path in `image`.
// The preview is read from that path, so nothing is copied to the input folder.

const NODE_TYPE = "BF_LoadImage";
const CHOOSE = "📂 Choose Image";

function showPreview(node) {
	const path = node.imageWidget.value.trim();
	if (!path) {
		node.imgs = undefined;
		node.setDirtyCanvas(true, true);
		return;
	}
	const img = new Image();
	img.onload = () => {
		node.imgs = [img];
		node.setDirtyCanvas(true, true);
	};
	img.onerror = () => {
		node.imgs = undefined;
		node.setDirtyCanvas(true, true);
	};
	img.src = api.apiURL(`/bf/view_image?${new URLSearchParams({ image: path, t: Date.now() })}`);
}

async function chooseImage(node) {
	node.chooseButton.disabled = true;
	node.setDirtyCanvas(true, true);
	try {
		const response = await fetch(api.apiURL("/bf/choose_image"), {
			method: "POST",
			headers: { "Content-Type": "application/json" },
			body: JSON.stringify({ image: node.imageWidget.value }),
		});
		const text = await response.text();
		let data;
		try {
			data = JSON.parse(text);
		} catch {
			throw new Error(`HTTP ${response.status}: ${text.slice(0, 200)}`);
		}
		if (data.error) {
			app.extensionManager.toast.add({ severity: "warn", summary: node.title, detail: data.error, life: 5000 });
		} else if (data.image) {
			node.imageWidget.value = data.image;
			showPreview(node);
		}
	} catch (err) {
		console.error("[BF_LoadImage]", err);
		app.extensionManager.toast.add({ severity: "error", summary: node.title, detail: String(err), life: 8000 });
	} finally {
		node.chooseButton.disabled = false;
		node.setDirtyCanvas(true, true);
	}
}

app.registerExtension({
	name: "BF.LoadImage",
	beforeRegisterNodeDef(nodeType, nodeData) {
		if (nodeData.name !== NODE_TYPE) return;
		const onNodeCreated = nodeType.prototype.onNodeCreated;
		nodeType.prototype.onNodeCreated = function () {
			const result = onNodeCreated?.apply(this, arguments);
			this.imageWidget = this.widgets.find((w) => w.name === "image");
			const callback = this.imageWidget.callback;
			this.imageWidget.callback = (...args) => {
				const result = callback?.apply(this.imageWidget, args);
				showPreview(this);
				return result;
			};
			this.chooseButton = this.addWidget("button", "choose_image", null, () => chooseImage(this), { serialize: false });
			this.chooseButton.serialize = false;
			this.chooseButton.label = CHOOSE;
			return result;
		};
		const onConfigure = nodeType.prototype.onConfigure;
		nodeType.prototype.onConfigure = function () {
			const result = onConfigure?.apply(this, arguments);
			showPreview(this);
			return result;
		};
	},
});
