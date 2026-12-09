const { app } = window.comfyAPI.app;
const { api } = window.comfyAPI.api;

// BF_LoadImage / BF_LoadVideo / BF_LoadAudio: Choose opens a file dialog on the ComfyUI machine and puts the
// full path in the path widget. The preview is read from that path, so nothing is copied to the input folder.

const NODES = {
	BF_LoadImage: { input: "image", kind: "image", label: "📂 Choose Image" },
	BF_LoadVideo: { input: "video", kind: "video", label: "📂 Choose Video" },
	BF_LoadAudio: { input: "audio", kind: "audio", label: "📂 Choose Audio" },
};

const fileURL = (path) => api.apiURL(`/bf/view_file?${new URLSearchParams({ path, t: Date.now() })}`);

function showImage(node, path) {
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
	img.src = fileURL(path);
}

function addVideoPreview(node) {
	const video = document.createElement("video");
	Object.assign(video, { controls: true, loop: true, muted: true, playsInline: true });
	Object.assign(video.style, { width: "100%", height: "100%", objectFit: "contain" });
	video.addEventListener("loadedmetadata", () => {
		// keep the node's width and fit its height to the video
		const width = node.size[0];
		const height = (width - 20) * (video.videoHeight / video.videoWidth);
		node.previewWidget.computeLayoutSize = () => ({ minHeight: height, minWidth: 0 });
		node.setSize([width, node.computeSize([width, 0])[1]]);
		node.setDirtyCanvas(true, true);
	});
	node.previewWidget = node.addDOMWidget("video_preview", "video", video, { serialize: false, hideOnZoom: false });
	node.previewWidget.serialize = false;
}

function showMedia(node, path) {
	const element = node.previewWidget.element;
	if (path) {
		element.src = fileURL(path);
	} else {
		element.removeAttribute("src");
		element.load();
	}
	element.classList.toggle("empty-audio-widget", !path);
}

function showPreview(node) {
	const path = node.pathWidget.value.trim();
	if (node.bfKind === "image") showImage(node, path);
	else showMedia(node, path);
}

async function choose(node) {
	node.chooseButton.disabled = true;
	node.setDirtyCanvas(true, true);
	try {
		const response = await fetch(api.apiURL("/bf/choose_file"), {
			method: "POST",
			headers: { "Content-Type": "application/json" },
			body: JSON.stringify({ kind: node.bfKind, path: node.pathWidget.value }),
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
		} else if (data.path) {
			node.pathWidget.value = data.path;
			showPreview(node);
		}
	} catch (err) {
		console.error("[BF Load]", err);
		app.extensionManager.toast.add({ severity: "error", summary: node.title, detail: String(err), life: 8000 });
	} finally {
		node.chooseButton.disabled = false;
		node.setDirtyCanvas(true, true);
	}
}

app.registerExtension({
	name: "BF.LoadMedia",
	beforeRegisterNodeDef(nodeType, nodeData) {
		const config = NODES[nodeData.name];
		if (!config) return;
		// the frontend's own audio player widget, as Load Audio uses
		if (config.kind === "audio") nodeData.input.required.audioUI = ["AUDIO_UI", {}];
		const onNodeCreated = nodeType.prototype.onNodeCreated;
		nodeType.prototype.onNodeCreated = function () {
			const result = onNodeCreated?.apply(this, arguments);
			this.bfKind = config.kind;
			this.pathWidget = this.widgets.find((w) => w.name === config.input);
			const callback = this.pathWidget.callback;
			this.pathWidget.callback = (...args) => {
				const result = callback?.apply(this.pathWidget, args);
				showPreview(this);
				return result;
			};
			this.chooseButton = this.addWidget("button", "choose_file", null, () => choose(this), { serialize: false });
			this.chooseButton.serialize = false;
			this.chooseButton.label = config.label;
			if (config.kind === "video") {
				addVideoPreview(this);
				this.decodeWidget = this.widgets.find((w) => w.name === "decode_frames");
				this.decodeWidget.hidden = true;
			}
			if (config.kind === "audio") {
				this.previewWidget = this.widgets.find((w) => w.name === "audioUI");
				// keep the button under the path, above the player
				this.widgets.splice(this.widgets.indexOf(this.chooseButton), 1);
				this.widgets.splice(this.widgets.indexOf(this.pathWidget) + 1, 0, this.chooseButton);
			}
			return result;
		};
		const onConfigure = nodeType.prototype.onConfigure;
		nodeType.prototype.onConfigure = function () {
			const result = onConfigure?.apply(this, arguments);
			showPreview(this);
			return result;
		};
		if (config.kind !== "video") return;
		// frames are decoded only while images is connected; a changed value also refreshes the node's cache
		const onConnectionsChange = nodeType.prototype.onConnectionsChange;
		nodeType.prototype.onConnectionsChange = function () {
			const result = onConnectionsChange?.apply(this, arguments);
			const images = this.outputs.find((o) => o.name === "images");
			this.decodeWidget.value = !!images?.links?.length;
			return result;
		};
	},
});
