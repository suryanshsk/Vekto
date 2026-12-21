const msg = document.getElementById('msg');
const providerSelect = document.getElementById('provider');
const modelInput = document.getElementById('model');
const apiKeyInput = document.getElementById('apiKey');
const baseUrlInput = document.getElementById('baseUrl');
const apiKeyLabel = document.getElementById('apiKeyLabel');
const baseUrlLabel = document.getElementById('baseUrlLabel');
const providerHelp = document.getElementById('providerHelp');

const providerFields = {
  gemini: { model: 'gemini_model', key: 'gemini_api_key', masked: 'gemini_api_key_masked', defaultModel: 'gemini-3.5-flash-lite' },
  openai: { model: 'openai_model', key: 'openai_api_key', masked: 'openai_api_key_masked', defaultModel: 'gpt-4.1-mini' },
  anthropic: { model: 'anthropic_model', key: 'anthropic_api_key', masked: 'anthropic_api_key_masked', defaultModel: 'claude-3-5-haiku-latest' },
  openrouter: { model: 'openrouter_model', key: 'openrouter_api_key', masked: 'openrouter_api_key_masked', defaultModel: 'openai/gpt-4.1-mini' },
  nvidia: { model: 'nvidia_model', key: 'nvidia_api_key', masked: 'nvidia_api_key_masked', defaultModel: 'meta/llama-3.3-70b-instruct', base: 'nvidia_base_url', defaultBase: 'https://integrate.api.nvidia.com/v1' },
  ollama: { model: 'ollama_model', defaultModel: 'qwen2.5:7b', base: 'ollama_base_url', defaultBase: 'http://127.0.0.1:11434/v1' },
  lmstudio: { model: 'lmstudio_model', defaultModel: 'local-model', base: 'lmstudio_base_url', defaultBase: 'http://127.0.0.1:1234/v1' },
  'openai-compatible': { model: 'openai_compatible_model', key: 'openai_compatible_api_key', masked: 'openai_compatible_api_key_masked', defaultModel: 'local-model', base: 'openai_compatible_base_url', defaultBase: 'http://127.0.0.1:8000/v1' },
};

let loadedConfig;

function showProviderFields() {
  const provider = providerSelect.value;
  const fields = providerFields[provider];
  modelInput.value = loadedConfig?.[fields.model] || fields.defaultModel;
  apiKeyInput.value = '';
  apiKeyInput.placeholder = fields.masked && loadedConfig?.[fields.masked]
    ? loadedConfig[fields.masked]
    : 'Enter key...';
  apiKeyInput.hidden = !fields.key;
  apiKeyLabel.hidden = !fields.key;
  baseUrlInput.value = fields.base ? (loadedConfig?.[fields.base] || fields.defaultBase) : '';
  baseUrlInput.hidden = !fields.base;
  baseUrlLabel.hidden = !fields.base;

  const hints = {
    gemini: 'Requests are sent to Google Gemini. Direct local shortcuts do not use this provider.',
    openai: 'Requests are sent to the OpenAI Chat Completions API.',
    anthropic: 'Requests are sent to the Anthropic Messages API.',
    openrouter: 'Requests are sent to OpenRouter using the selected provider/model ID.',
    nvidia: 'Requests are sent to NVIDIA NIM using an OpenAI-compatible API.',
    ollama: 'Requests stay on your machine when this points to a local Ollama server.',
    lmstudio: 'Requests stay on your machine when this points to a local LM Studio server.',
    'openai-compatible': 'Use HTTPS for remote endpoints; plain HTTP is allowed only for localhost.',
  };
  providerHelp.textContent = hints[provider];
}

window.vekto.getConfig().then((cfg) => {
  loadedConfig = cfg;
  providerSelect.value = cfg.provider || 'gemini';
  showProviderFields();
  document.getElementById('wakeWord').value = cfg.wake_word || '';
  document.getElementById('whisperModel').value = cfg.whisper_model || 'base';
  document.getElementById('whisperLanguage').value = cfg.whisper_language || 'en';
  document.getElementById('alwaysListen').checked = Boolean(cfg.always_listen);
  document.getElementById('requireWakeWord').checked = cfg.require_wake_word !== false;
  document.getElementById('persistentBrowser').checked = Boolean(cfg.browser_persistent_context);
  document.getElementById('executionMode').value = cfg.execution_mode || 'drive';
  document.getElementById('startUrl').value = cfg.browser_start_url || '';
}).catch(() => {
  msg.className = 'msg err';
  msg.textContent = 'Unable to load settings. Make sure the Core Hub is running.';
});

providerSelect.addEventListener('change', showProviderFields);

document.getElementById('save').addEventListener('click', async () => {
  try {
    const provider = providerSelect.value;
    const fields = providerFields[provider];
    const payload = {
      provider,
      [fields.model]: modelInput.value.trim(),
      wake_word: document.getElementById('wakeWord').value.trim(),
      whisper_model: document.getElementById('whisperModel').value.trim(),
      whisper_language: document.getElementById('whisperLanguage').value.trim(),
      always_listen: document.getElementById('alwaysListen').checked,
      require_wake_word: document.getElementById('requireWakeWord').checked,
      browser_persistent_context: document.getElementById('persistentBrowser').checked,
      execution_mode: document.getElementById('executionMode').value,
      browser_start_url: document.getElementById('startUrl').value.trim(),
    };
    if (fields.key && apiKeyInput.value.trim()) payload[fields.key] = apiKeyInput.value.trim();
    if (fields.base) payload[fields.base] = baseUrlInput.value.trim();

    await window.vekto.saveConfig(payload);
    loadedConfig = await window.vekto.getConfig();
    apiKeyInput.value = '';
    showProviderFields();
    msg.className = 'msg';
    msg.textContent = 'Saved. Changes apply immediately.';
  } catch {
    msg.className = 'msg err';
    msg.textContent = 'Failed to save. Check the Core Hub and provider settings.';
  }
});
