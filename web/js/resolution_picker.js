const { app } = window.comfyAPI.app;

// Pickers for BF_ResolutionPicker: list the sizes that fit an aspect ratio, a megapixel target and a
// multiple, and write the picked one into the node's hidden width/height widgets. Only width/height reach the backend.

const NODE_TYPE = "BF_ResolutionPicker";
const RATIOS = ["1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "9:21", "21:9"];
const MULTIPLES = [8, 16, 32, 64, 128];
const MAX_CHOICES = 12;
const MP = 1024 * 1024; // same megapixel as the core Resolution Selector

function parseRatio(text) {
	return text.split(":").map(Number);
}

// Sizes within 1% of the ratio and 25% of the target, plus the plain rounded size the core node would pick
function sizesFor(ratioText, megapixels, multiple) {
	const [rw, rh] = parseRatio(ratioText);
	const ratio = rw / rh;
	const target = megapixels * MP;
	const snap = (v) => Math.max(multiple, Math.round(v / multiple) * multiple);
	const idealWidth = Math.sqrt(target * ratio);
	const rounded = { width: snap(idealWidth), height: snap(idealWidth / ratio) };
	const sizes = [rounded];
	for (let width = snap(idealWidth * 0.85); width <= idealWidth * 1.15; width += multiple) {
		const h = width / ratio / multiple;
		for (const height of new Set([Math.floor(h) * multiple, Math.ceil(h) * multiple])) {
			if (height < multiple || (width === rounded.width && height === rounded.height)) continue;
			if (Math.abs(width / height / ratio - 1) <= 0.01 && Math.abs((width * height) / target - 1) <= 0.25) sizes.push({ width, height });
		}
	}
	sizes.sort((a, b) => Math.abs(a.width * a.height - target) - Math.abs(b.width * b.height - target));
	return { rounded, sizes: sizes.slice(0, MAX_CHOICES).sort((a, b) => a.width - b.width || a.height - b.height) };
}

function labelFor({ width, height }, ratioText) {
	const [rw, rh] = parseRatio(ratioText);
	const percent = Math.round((width / height / (rw / rh) - 1) * 1000) / 10;
	const fit = width * rh === height * rw ? `exact ${ratioText}` : percent === 0 ? `~${ratioText}` : `${percent > 0 ? "+" : ""}${percent.toFixed(1)}%`;
	return `${width} × ${height}  (${((width * height) / MP).toFixed(2)} MP, ${fit})`;
}

function addPickers(node) {
	node.properties.picker ??= { aspect_ratio: "1:1", megapixels: 1, multiple: 32 };
	const state = () => node.properties.picker;
	const current = () => sizesFor(state().aspect_ratio, state().megapixels, state().multiple);
	const width = node.widgets.find((w) => w.name === "width");
	const height = node.widgets.find((w) => w.name === "height");

	const helper = (w) => {
		w.serialize = false;
		w.options.serialize = false;
		return w;
	};
	const showPicked = () => {
		resolution.value = labelFor({ width: width.value, height: height.value }, state().aspect_ratio);
		node.setDirtyCanvas(true, true);
	};
	const apply = (size) => {
		width.value = size.width;
		height.value = size.height;
		showPicked();
	};
	const onChange = (key) => (value) => {
		state()[key] = value;
		apply(current().rounded);
	};

	const aspect = helper(node.addWidget("combo", "aspect_ratio", state().aspect_ratio, onChange("aspect_ratio"), { values: RATIOS }));
	const megapixels = helper(node.addWidget("number", "megapixels", state().megapixels, onChange("megapixels"), { min: 0.1, max: 16, step: 0.1, step2: 0.01, round: 0.01, precision: 2 }));
	const multiple = helper(node.addWidget("combo", "multiple", state().multiple, onChange("multiple"), { values: MULTIPLES }));
	const resolution = helper(node.addWidget("combo", "resolution", "", (label) => {
		const size = current().sizes.find((s) => labelFor(s, state().aspect_ratio) === label);
		if (size) apply(size);
	}, { get values() { return current().sizes.map((s) => labelFor(s, state().aspect_ratio)); } }));

	// width/height are set only from the list; they stay as hidden backend inputs
	width.hidden = true;
	height.hidden = true;

	node.restorePickers = () => {
		aspect.value = state().aspect_ratio;
		megapixels.value = state().megapixels;
		multiple.value = state().multiple;
		showPicked();
	};
	apply(current().rounded);
	node.setSize([Math.max(node.size[0], 340), node.computeSize()[1]]);
}

app.registerExtension({
	name: "BF.ResolutionPicker",
	beforeRegisterNodeDef(nodeType, nodeData) {
		if (nodeData.name !== NODE_TYPE) return;
		const onNodeCreated = nodeType.prototype.onNodeCreated;
		nodeType.prototype.onNodeCreated = function () {
			const result = onNodeCreated?.apply(this, arguments);
			addPickers(this);
			return result;
		};
		// a link would override the picked size, so the hidden width/height inputs take none
		nodeType.prototype.onConnectInput = () => false;
		const onConfigure = nodeType.prototype.onConfigure;
		nodeType.prototype.onConfigure = function () {
			const result = onConfigure?.apply(this, arguments);
			this.restorePickers();
			return result;
		};
	},
});
