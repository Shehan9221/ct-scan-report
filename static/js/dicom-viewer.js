// dicom-viewer.js

const viewerState = {
    imageIds: [],
    currentLayout: '1x1',
    activeTool: 'Wwwc',
    extractedMetadata: {}
};

function initCornerstone() {
    cornerstoneWADOImageLoader.external.cornerstone = cornerstone;
    cornerstoneWADOImageLoader.external.dicomParser = dicomParser;
    cornerstoneTools.external.cornerstone = cornerstone;
    cornerstoneTools.external.Hammer = Hammer;
    cornerstoneTools.external.cornerstoneMath = cornerstoneMath;

    cornerstoneTools.init();

    // Setup Tools
    const WwwcTool = cornerstoneTools.WwwcTool;
    const PanTool = cornerstoneTools.PanTool;
    const ZoomTool = cornerstoneTools.ZoomTool;
    const EllipticalRoiTool = cornerstoneTools.EllipticalRoiTool;
    const StackScrollMouseWheelTool = cornerstoneTools.StackScrollMouseWheelTool;

    cornerstoneTools.addTool(WwwcTool);
    cornerstoneTools.addTool(PanTool);
    cornerstoneTools.addTool(ZoomTool);
    cornerstoneTools.addTool(EllipticalRoiTool);
    cornerstoneTools.addTool(StackScrollMouseWheelTool);

    // Set default active tool
    cornerstoneTools.setToolActive('Wwwc', { mouseButtonMask: 1 });
    cornerstoneTools.setToolActive('StackScrollMouseWheel', {});
}

function handleFileSelect(evt) {
    const files = evt.target.files;
    if (files.length === 0) return;

    viewerState.imageIds = [];
    for (let i = 0; i < files.length; i++) {
        const imageId = cornerstoneWADOImageLoader.wadouri.fileManager.add(files[i]);
        viewerState.imageIds.push(imageId);
    }

    // Try to load the first image to extract metadata
    cornerstone.loadAndCacheImage(viewerState.imageIds[0]).then(image => {
        extractMetadata(image);
        updateLayout(viewerState.currentLayout);
    }).catch(err => {
        console.error("Error loading DICOM:", err);
        alert("Failed to load DICOM files. Ensure they are valid .dcm format.");
    });
}

function extractMetadata(image) {
    if (!image.data) return;

    // Safely extract tags using string()
    const getTag = (tag) => {
        try {
            return image.data.string(tag) || 'N/A';
        } catch {
            return 'N/A';
        }
    };

    viewerState.extractedMetadata = {
        'Patient Name': getTag('x00100010').replace(/\^/g, ' '),
        'Patient ID': getTag('x00100020'),
        'Patient Age': getTag('x00101010'),
        'Patient Sex': getTag('x00100040'),
        'Study Date': getTag('x00080020'),
        'Modality': getTag('x00080060'),
        'Institution': getTag('x00080080'),
        'kVp': getTag('x00180060'),
        'Tube Current (mA)': getTag('x00181151'),
        'Slice Thickness': getTag('x00180050')
    };

    // We no longer populate metadata view in the viewer step as it's done in patient.html
    // populateMetadataView();
}

function populateMetadataView() {
    // Removed to prevent crashes. Function kept for API compatibility.
}

function updateLayout(layout) {
    viewerState.currentLayout = layout;
    const grid = document.getElementById('dicom-grid');
    grid.className = `dicom-grid grid-${layout} w-full`;
    grid.innerHTML = '';

    // Disable cornerstone on old viewports if they exist
    cornerstone.getEnabledElements().forEach(e => {
        cornerstone.disable(e.element);
    });

    let numViewports = 1;
    if (layout === '1x2') numViewports = 2;
    if (layout === '2x2') numViewports = 4;

    for (let i = 0; i < numViewports; i++) {
        const vpContainer = document.createElement('div');
        vpContainer.className = 'viewport-container';

        const vpElement = document.createElement('div');
        vpElement.className = 'viewport-element';
        vpElement.oncontextmenu = () => false; // disable right click menu

        vpContainer.appendChild(vpElement);
        grid.appendChild(vpContainer);

        cornerstone.enable(vpElement);

        if (viewerState.imageIds.length > 0) {
            const stack = {
                currentImageIdIndex: i % viewerState.imageIds.length,
                imageIds: viewerState.imageIds
            };

            cornerstone.loadAndCacheImage(viewerState.imageIds[stack.currentImageIdIndex]).then(image => {
                cornerstone.displayImage(vpElement, image);
                cornerstoneTools.addStackStateManager(vpElement, ['stack']);
                cornerstoneTools.addToolState(vpElement, 'stack', stack);
            });
        }
    }

    lucide.createIcons();
}

function setActiveTool(toolName, btnId) {
    const tools = ['Wwwc', 'Pan', 'Zoom', 'EllipticalRoi'];
    tools.forEach(t => cornerstoneTools.setToolPassive(t));
    cornerstoneTools.setToolActive(toolName, { mouseButtonMask: 1 });

    // Update UI
    ['tool-wwwc', 'tool-pan', 'tool-zoom', 'tool-roi'].forEach(id => {
        document.getElementById(id).classList.remove('active');
    });
    document.getElementById(btnId).classList.add('active');
}

// Event Listeners
document.addEventListener('DOMContentLoaded', () => {
    initCornerstone();

    document.getElementById('dicom-file-input').addEventListener('change', handleFileSelect);

    document.getElementById('layout-select').addEventListener('change', (e) => {
        updateLayout(e.target.value);
    });

    document.getElementById('tool-wwwc').addEventListener('click', () => setActiveTool('Wwwc', 'tool-wwwc'));
    document.getElementById('tool-pan').addEventListener('click', () => setActiveTool('Pan', 'tool-pan'));
    document.getElementById('tool-zoom').addEventListener('click', () => setActiveTool('Zoom', 'tool-zoom'));
    document.getElementById('tool-roi').addEventListener('click', () => setActiveTool('EllipticalRoi', 'tool-roi'));

    document.getElementById('tool-wwwc').addEventListener('click', () => setActiveTool('Wwwc', 'tool-wwwc'));
    document.getElementById('tool-pan').addEventListener('click', () => setActiveTool('Pan', 'tool-pan'));
    document.getElementById('tool-zoom').addEventListener('click', () => setActiveTool('Zoom', 'tool-zoom'));
    document.getElementById('tool-roi').addEventListener('click', () => setActiveTool('EllipticalRoi', 'tool-roi'));

    // Initial state
    document.getElementById('tool-wwwc').classList.add('active');
});
