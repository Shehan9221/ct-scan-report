// Configuration and State
const state = {
    apiKey: localStorage.getItem('gemini_api_key') || '',
    clinicalHistory: '',
    shortFindings: '',
    finalReport: '',
    isDarkMode: true
};

// DOM Elements
const elements = {
    apiKeyBtn: document.getElementById('api-key-btn'),
    modal: document.getElementById('api-key-modal'),
    apiKeyInput: document.getElementById('api-key-input'),
    saveKeyBtn: document.getElementById('btn-save-key'),
    closeModalBtn: document.getElementById('btn-close-modal'),

    // Inputs
    clinicalHistoryInput: document.getElementById('clinical-history'),
    shortFindingsInput: document.getElementById('short-findings'),
    btnGenerate: document.getElementById('btn-generate'),

    // Outputs
    finalReportOutput: document.getElementById('final-report'),
    loadingOverlay: document.getElementById('loading-overlay'),
    outputToolbar: document.getElementById('output-toolbar'),
    btnCopy: document.getElementById('btn-copy'),
    btnDownload: document.getElementById('btn-download'),

    // New UI Elements
    themeToggleBtn: document.getElementById('theme-toggle'),
    reviewSection: document.getElementById('review-section'),
    amendmentInput: document.getElementById('amendment-input'),
    btnUpdateReport: document.getElementById('btn-update-report'),
    btnApprove: document.getElementById('btn-approve')
};

// Initialize the application
function init() {
    lucide.createIcons();
    updateApiKeyUI();
    attachGlobalListeners();
}

function updateApiKeyUI() {
    if (state.apiKey) {
        elements.apiKeyBtn.innerHTML = `<i data-lucide="key"></i> API Key Set`;
        elements.apiKeyInput.value = state.apiKey;
    } else {
        elements.apiKeyBtn.innerHTML = `<i data-lucide="key"></i> Configure API Key`;
    }
    lucide.createIcons();
}

function attachGlobalListeners() {
    // API Key Modal Logic
    elements.apiKeyBtn.addEventListener('click', () => {
        elements.modal.classList.add('active');
    });

    elements.closeModalBtn.addEventListener('click', () => {
        elements.modal.classList.remove('active');
    });

    elements.saveKeyBtn.addEventListener('click', () => {
        state.apiKey = elements.apiKeyInput.value.trim();
        localStorage.setItem('gemini_api_key', state.apiKey);
        updateApiKeyUI();
        elements.modal.classList.remove('active');
    });

    // Theme Toggle Logic
    elements.themeToggleBtn.addEventListener('click', () => {
        state.isDarkMode = !state.isDarkMode;
        document.body.classList.toggle('light-mode', !state.isDarkMode);
        const icon = elements.themeToggleBtn.querySelector('i');
        icon.setAttribute('data-lucide', state.isDarkMode ? 'sun' : 'moon');
        lucide.createIcons();
    });

    // Generate Logic
    elements.btnGenerate.addEventListener('click', handleGenerateReport);

    // Amendment Logic
    elements.btnUpdateReport.addEventListener('click', handleAmendReport);

    // Approval Logic
    elements.btnApprove.addEventListener('click', () => {
        elements.finalReportOutput.setAttribute('readonly', true);
        elements.reviewSection.classList.add('hidden');
        elements.outputToolbar.style.display = 'flex';

        // Transition to Viewer Workflow
        document.getElementById('report-workspace').classList.add('hidden');
        document.getElementById('viewer-workspace').classList.remove('hidden');
    });

    // Output Toolbar Logic
    elements.btnCopy.addEventListener('click', () => {
        if (!state.finalReport) return;
        navigator.clipboard.writeText(state.finalReport).then(() => {
            const icon = elements.btnCopy.querySelector('i');
            const oldIcon = icon.getAttribute('data-lucide');
            icon.setAttribute('data-lucide', 'check');
            lucide.createIcons();
            setTimeout(() => {
                icon.setAttribute('data-lucide', oldIcon);
                lucide.createIcons();
            }, 2000);
        });
    });

    elements.btnDownload.addEventListener('click', () => {
        if (!state.finalReport) return;

        // Grab the latest text from the textarea in case the user edited it
        const reportText = elements.finalReportOutput.value;
        const blob = new Blob([reportText], { type: 'text/plain' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = 'CT_Scan_Report.txt';
        a.click();
        URL.revokeObjectURL(url);
    });
}

async function handleGenerateReport() {
    state.clinicalHistory = elements.clinicalHistoryInput.value.trim();
    state.shortFindings = elements.shortFindingsInput.value.trim();

    if (!state.clinicalHistory || !state.shortFindings) {
        alert("Please enter both Clinical History and your Short-form Findings.");
        return;
    }

    if (!state.apiKey) {
        alert("Please configure your Gemini API Key first.");
        elements.modal.classList.add('active');
        return;
    }

    // UI State Loading
    const originalText = elements.btnGenerate.innerHTML;
    elements.btnGenerate.innerHTML = `<i data-lucide="loader-2" class="spin"></i> Generating...`;
    elements.btnGenerate.disabled = true;

    elements.loadingOverlay.classList.remove('hidden');
    elements.finalReportOutput.value = '';
    elements.finalReportOutput.setAttribute('readonly', true);
    elements.outputToolbar.style.display = 'none';

    try {
        const generatedReport = await callGeminiAPI();
        state.finalReport = generatedReport;

        // UI State Success
        elements.finalReportOutput.value = state.finalReport;
        elements.finalReportOutput.removeAttribute('readonly');
        elements.reviewSection.classList.remove('hidden');
        elements.outputToolbar.style.display = 'none'; // hidden until approved

    } catch (e) {
        alert("Error generating report: " + e.message);
    } finally {
        elements.btnGenerate.innerHTML = originalText;
        elements.btnGenerate.disabled = false;
        elements.loadingOverlay.classList.add('hidden');
        lucide.createIcons();
    }
}

async function callGeminiAPI() {
    const systemPrompt = `You are a highly experienced, expert neuroradiologist.
Your task is to take the provided clinical history and a doctor's raw, short-form shorthand findings, and expand them into a complete, formally structured, and medically verified CT scan report.

The report MUST be structured using these standard sections:
- CLINICAL INDICATION
- TECHNIQUE (Assume standard CT Brain without contrast unless the shorthand implies otherwise)
- FINDINGS (Organize beautifully and professionally, translating shorthand like 'RMCA' into 'Right Middle Cerebral Artery', translating '~3mm' to 'approximately 3 mm', etc.)
- IMPRESSION (Synthesize a clear, concise summary of the primary findings)

Respond ONLY with the finalized text of the report. Do not include markdown blocks or introductory conversation, just the raw report text spacing.`;

    const userPrompt = `
Clinical History:
${state.clinicalHistory}

Radiologist Short-form Findings:
${state.shortFindings}
`;

    const fullPrompt = systemPrompt + "\n\n" + userPrompt;

    const response = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=${state.apiKey}`, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({
            contents: [{
                parts: [{ text: fullPrompt }]
            }],
            generationConfig: {
                temperature: 0.2
            }
        })
    });

    if (!response.ok) {
        throw new Error(`API returned status ${response.status}`);
    }

    const data = await response.json();
    return data.candidates[0].content.parts[0].text.trim();
}

async function handleAmendReport() {
    const amendmentText = elements.amendmentInput.value.trim();
    if (!amendmentText) {
        alert("Please enter an amendment instruction.");
        return;
    }

    if (!state.apiKey) {
        alert("Please configure your Gemini API Key first.");
        elements.modal.classList.add('active');
        return;
    }

    // UI State Loading
    const originalText = elements.btnUpdateReport.innerHTML;
    elements.btnUpdateReport.innerHTML = `<i data-lucide="loader-2" class="spin"></i> Updating...`;
    elements.btnUpdateReport.disabled = true;

    elements.finalReportOutput.setAttribute('readonly', true);

    try {
        const revisedReport = await callGeminiAPIForAmendment(amendmentText);
        state.finalReport = revisedReport;
        elements.finalReportOutput.value = state.finalReport;
        elements.amendmentInput.value = ''; // clear input
    } catch (e) {
        alert("Error revising report: " + e.message);
    } finally {
        elements.btnUpdateReport.innerHTML = originalText;
        elements.btnUpdateReport.disabled = false;
        elements.finalReportOutput.removeAttribute('readonly');
        lucide.createIcons();
    }
}

async function callGeminiAPIForAmendment(amendmentInstruction) {
    const systemPrompt = `You are a highly experienced, expert neuroradiologist refining a draft CT scan report.
Your task is to take the current draft of the medical report and intelligently apply the requested amendment or adjustment instruction.
Maintain the exact required medical formatting (CLINICAL INDICATION, TECHNIQUE, FINDINGS, IMPRESSION).
Respond ONLY with the finalized revised text of the report. Do not include markdown blocks or introductory conversation.`;

    const userPrompt = `
Current Draft Report:
${state.finalReport}

Requested Amendment/Instruction:
${amendmentInstruction}
`;

    const fullPrompt = systemPrompt + "\n\n" + userPrompt;

    const response = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=${state.apiKey}`, {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json'
        },
        body: JSON.stringify({
            contents: [{
                parts: [{ text: fullPrompt }]
            }],
            generationConfig: {
                temperature: 0.2
            }
        })
    });

    if (!response.ok) {
        throw new Error(`API returned status ${response.status}`);
    }

    const data = await response.json();
    return data.candidates[0].content.parts[0].text.trim();
}

// Ensure icons with .spin animate
const style = document.createElement('style');
style.textContent = `
            .spin { animation: spin 2s linear infinite; }
            `;
document.head.appendChild(style);

// Start app
document.addEventListener('DOMContentLoaded', init);
