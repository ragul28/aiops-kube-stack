export class ApiError extends Error {
  constructor(message, status = 0, payload = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.payload = payload;
  }
}

async function requestJson(path, options = {}) {
  const { signal, method = 'GET', body } = options;
  const headers = {
    Accept: 'application/json',
  };

  const fetchOptions = {
    method,
    headers,
    cache: 'no-store',
    signal,
  };

  if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    fetchOptions.body = JSON.stringify(body);
  }

  let response;
  try {
    response = await fetch(path, fetchOptions);
  } catch (err) {
    if (err?.name === 'AbortError') {
      throw err;
    }
    throw new ApiError('Unable to reach the SentinelOps API. Check that the backend service is running.', 0);
  }

  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }

  if (!response.ok) {
    const serverMessage =
      (data && typeof data === 'object' && (data.error || data.message || data.detail)) ||
      (text && text.length < 200 ? text : null);
    const message = serverMessage
      ? `${serverMessage} (HTTP ${response.status})`
      : `Request to ${path} failed with HTTP ${response.status}`;
    throw new ApiError(message, response.status, data);
  }

  return data;
}

export async function fetchStatus(signal) {
  const data = await requestJson('/api/status', { signal });
  if (!data || typeof data !== 'object') {
    throw new ApiError('Received malformed status response.');
  }
  return {
    model: typeof data.model === 'string' ? data.model : '',
    ready: Boolean(data.ready),
    region: typeof data.region === 'string' ? data.region : '',
    diagnostics_enabled: Boolean(data.diagnostics_enabled),
  };
}

export async function fetchScenarios(signal, mode = 'simulation', refresh = false) {
  const params = new URLSearchParams();
  if (mode && mode !== 'simulation') {
    params.set('mode', mode);
  }
  if (refresh) {
    params.set('refresh', 'true');
  }
  const query = params.toString();
  const path = query ? `/api/scenarios?${query}` : '/api/scenarios';
  const data = await requestJson(path, { signal });
  if (!Array.isArray(data)) {
    throw new ApiError('Received malformed scenarios response.');
  }
  return data;
}

export async function fetchInvestigations(signal) {
  const data = await requestJson('/api/investigations', { signal });
  if (!Array.isArray(data)) {
    throw new ApiError('Received malformed investigations response.');
  }
  return data;
}

export async function fetchInvestigation(id, signal) {
  if (!id) {
    throw new ApiError('Investigation ID is required.');
  }
  const data = await requestJson(`/api/investigations/${encodeURIComponent(id)}`, { signal });
  if (!data || typeof data !== 'object') {
    throw new ApiError('Received malformed investigation report.');
  }
  return data;
}

export async function createInvestigation(scenarioId, diagnostic = '', signal) {
  const payload = { scenario: scenarioId };
  if (diagnostic) {
    payload.diagnostic = diagnostic;
  }
  const data = await requestJson('/api/investigations', {
    method: 'POST',
    body: payload,
    signal,
  });
  if (!data || typeof data.id !== 'string' || !data.id) {
    throw new ApiError('API did not return a valid investigation ID.');
  }
  return data;
}

export async function fetchCloudOverview(signal, refresh = false) {
  const path = refresh ? '/api/cloud/overview?refresh=true' : '/api/cloud/overview';
  const data = await requestJson(path, { signal });
  if (!data || typeof data !== 'object') {
    throw new ApiError('Received malformed Cloud OS overview.');
  }
  return data;
}

export async function fetchCloudSecurity(signal, refresh = false) {
  const path = refresh ? '/api/cloud/security?refresh=true' : '/api/cloud/security';
  const data = await requestJson(path, { signal });
  if (!data || typeof data !== 'object') {
    throw new ApiError('Received malformed security posture response.');
  }
  return data;
}

export async function fetchCloudLogs(signal, refresh = false) {
  const path = refresh ? '/api/cloud/logs?refresh=true' : '/api/cloud/logs';
  const data = await requestJson(path, { signal });
  if (!data || typeof data !== 'object') {
    throw new ApiError('Received malformed live logs response.');
  }
  return data;
}

export async function sendChatMessage({
  message,
  scenarioId,
  mode = 'simulation',
  history = [],
  allowSandbox = true,
  forceSandbox = false,
  signal,
}) {
  const data = await requestJson('/api/chat', {
    method: 'POST',
    body: {
      message,
      scenario_id: scenarioId || null,
      mode,
      history,
      allow_sandbox: allowSandbox,
      force_sandbox: forceSandbox,
    },
    signal,
  });
  if (!data || typeof data.reply !== 'string') {
    throw new ApiError('Received malformed chat response.');
  }
  return data;
}
