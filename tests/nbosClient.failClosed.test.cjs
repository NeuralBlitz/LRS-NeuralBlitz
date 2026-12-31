'use strict';

// Regression tests for the TypeScript NBOS client without requiring a running VS Code host.
// TypeScript is a declared development dependency; axios and vscode are isolated here.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const ts = require('typescript');

const source = fs.readFileSync(path.join(__dirname, '../src/util/nbosClient.ts'), 'utf8');
const compiled = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, esModuleInterop: true },
  reportDiagnostics: true,
});
assert.equal((compiled.diagnostics || []).filter(d => d.category === ts.DiagnosticCategory.Error).length, 0);

function createHarness({
  post = async () => ({ data: { ok: true } }),
  get = async () => ({ data: {} }),
  request = async () => ({ data: { ok: true }, status: 200 }),
  endpoint = 'http://127.0.0.1:8765',
  endpointScope = 'user',
  capabilityResponse = {
    protocol: 'nbos/1',
    compatible: true,
    execution_modes: ['command', 'file', 'source'],
    operations: [
      'POST /boot', 'POST /execute', 'GET /status', 'POST /introspect',
      'GET /debug/stack', 'GET /debug/variables/*',
      'POST /debug/continue', 'POST /debug/stepOver',
      'POST /debug/stepInto', 'POST /debug/stepOut',
      'POST /debug/pause', 'POST /debug/evaluate',
      'POST /sessions', 'GET /sessions/*',
      'POST /sessions/*/execute', 'DELETE /sessions/*',
    ],
  },
} = {}) {
  const requests = [];
  const savedSecrets = new Map();
  const secrets = {
    get: async (key) => savedSecrets.get(key),
    store: async (key, value) => { savedSecrets.set(key, value); },
    delete: async (key) => { savedSecrets.delete(key); },
  };
  let requestInterceptor;
  const client = {
    post: async (endpoint, body, config) => {
      requests.push({ method: 'POST', endpoint, body, config });
      return post(endpoint, body);
    },
    get: async (endpoint, config) => {
      requests.push({ method: 'GET', endpoint, config });
      if (endpoint === '/nbos/v1/capabilities') {
        return { data: capabilityResponse };
      }
      return get(endpoint);
    },
    request: async options => {
      requests.push({
        method: options.method,
        endpoint: options.url,
        config: options,
        body: options.data,
      });
      return request(options);
    },
    interceptors: { request: { use: (handler) => { requestInterceptor = handler; } } },
  };
  const vscode = {
    workspace: {
      getConfiguration: () => ({
        get: (key, fallback) => {
          if (key === 'authToken') throw new Error('Legacy plaintext authToken setting must not be read');
          return key === 'nbosEndpoint' ? endpoint : fallback;
        },
        inspect: (key) => key === 'nbosEndpoint'
          ? {
              globalValue: endpointScope === 'user' ? endpoint : undefined,
              workspaceValue: endpointScope === 'workspace' ? endpoint : undefined,
              workspaceFolderValue: endpointScope === 'folder' ? endpoint : undefined,
              workspaceLanguageValue: endpointScope === 'language-workspace' ? endpoint : undefined,
              workspaceFolderLanguageValue: endpointScope === 'language-folder' ? endpoint : undefined,
            }
          : undefined,
      }),
    },
  };
  const exports = {};
  vm.runInNewContext(compiled.outputText, {
    exports,
    require: (name) => {
      if (name === 'vscode') return vscode;
      if (name === 'axios') return { __esModule: true, default: { create: () => client } };
      throw new Error('Unexpected import: ' + name);
    },
    console,
    encodeURIComponent,
    URL,
  }, { filename: 'nbosClient.compiled.cjs' });
  return {
    client: new exports.NBOSClient(secrets),
    requests, secrets,
    tokenKey: exports.NBOS_TOKEN_SECRET_KEY,
    interceptRequest: async (config) => requestInterceptor(config),
  };
}

test('successful boot connects only after backend confirmation', async () => {
  const { client, requests } = createHarness();
  assert.equal(client.isConnected(), false);
  await client.boot({ mode: 'Sentio' });
  assert.equal(client.isConnected(), true);
  assert.deepEqual(requests.map(x => x.endpoint), ['/nbos/v1/capabilities', '/boot']);
});

test('rejected boot remains disconnected and surfaces the backend error', async () => {
  const { client } = createHarness({
    post: async () => ({ data: { ok: false, error: { message: 'boot denied' } } }),
  });
  await assert.rejects(client.boot({ mode: 'Sentio' }), /boot denied/);
  assert.equal(client.isConnected(), false);
});

test('network boot failure is never converted to mock success', async () => {
  const { client } = createHarness({
    post: async () => { throw new Error('offline'); },
  });
  await assert.rejects(client.boot({ mode: 'Dynamo' }), /offline/);
  assert.equal(client.isConnected(), false);
});

test('a failed second boot clears previously connected state', async () => {
  let attempts = 0;
  const { client } = createHarness({
    post: async () => (++attempts === 1 ? { data: { ok: true } } : Promise.reject(new Error('offline'))),
  });
  await client.boot({ mode: 'Hybrid' });
  assert.equal(client.isConnected(), true);
  await assert.rejects(client.boot({ mode: 'Hybrid' }), /offline/);
  assert.equal(client.isConnected(), false);
});

test('unavailable execute, status, introspect and debug endpoints propagate failure', async () => {
  const offline = async () => { throw new Error('backend unavailable'); };
  const { client } = createHarness({ post: offline, get: offline });
  const operations = [
    () => client.executeFile('main.nbcl'),
    () => client.executeCommand('/status'),
    () => client.getStackTrace(),
    () => client.getVariables('local'),
    () => client.continue(),
    () => client.stepOver(),
    () => client.stepInto(),
    () => client.stepOut(),
    () => client.pause(),
    () => client.evaluate('a'),
    () => client.getStatus(),
    () => client.introspect('local'),
  ];
  for (const operation of operations) {
    await assert.rejects(operation(), /backend unavailable/);
  }
});

test('execution must not report completed for a rejected backend response', async () => {
  const { client } = createHarness({
    post: async () => ({ data: { ok: false, error: { message: 'not authorized' } } }),
  });
  const result = await client.executeFile('main.nbcl');
  assert.equal(result.completed, false);
  assert.equal(result.error, 'not authorized');
});

test('debug scope is URL-encoded and disconnect resets local state', async () => {
  const { client, requests } = createHarness({
    get: async () => ({ data: { variables: {} } }),
  });
  await client.getVariables('local/scope space');
  assert.deepEqual(requests.map(x => x.endpoint), [
    '/nbos/v1/capabilities', '/debug/variables/local%2Fscope%20space',
  ]);
  await client.boot({ mode: 'Sentio' });
  client.disconnect();
  assert.equal(client.isConnected(), false);
});


test('executeFile requires explicit backend completion evidence', async () => {
  const { client } = createHarness({
    post: async () => ({ data: { ok: true, completed: true } }),
  });
  const result = await client.executeFile('main.nbcl');
  assert.equal(result.completed, true);
  assert.equal(result.stopped, false);
});

test('backend acknowledgement alone cannot masquerade as execution completion', async () => {
  const { client } = createHarness({
    post: async () => ({ data: { ok: true } }),
  });
  await assert.rejects(client.executeFile('main.nbcl'), /did not confirm execution completion/);
});

test('contradictory completion and stopped flags are rejected', async () => {
  const { client } = createHarness({
    post: async () => ({ data: { ok: true, stopped: true, completed: true, line: 8 } }),
  });
  await assert.rejects(client.executeFile('main.nbcl'), /Contradictory NBOS execution response/);
});

test('a real stopped response never simultaneously reports completion', async () => {
  const { client } = createHarness({
    post: async () => ({ data: { ok: true, stopped: true, line: 8 } }),
  });
  const result = await client.executeFile('main.nbcl');
  assert.equal(result.completed, false);
  assert.equal(result.stopped, true);
  assert.equal(result.line, 8);
});

test('malformed backend execution responses fail closed', async () => {
  const { client } = createHarness({
    post: async () => ({ data: { ok: 'true', completed: true } }),
  });
  await assert.rejects(client.executeFile('main.nbcl'), /missing boolean ok/);
});

test('backend rejection cannot claim completion even with a conflicting completed flag', async () => {
  const { client } = createHarness({
    post: async () => ({ data: { ok: false, completed: true, error: { message: 'denied' } } }),
  });
  const result = await client.executeFile('main.nbcl');
  assert.equal(result.completed, false);
  assert.equal(result.error, 'denied');
});

test('boot does not accept a truthy nonboolean ok response', async () => {
  const { client } = createHarness({ post: async () => ({ data: { ok: 'yes' } }) });
  await assert.rejects(client.boot({ mode: 'Sentio' }), /rejected the boot request/);
  assert.equal(client.isConnected(), false);
});

test('command execution requires boolean ok without losing backend rejection details', async () => {
  const invalid = createHarness({ post: async () => ({ data: { result: 'done' } }) });
  await assert.rejects(invalid.client.executeCommand('/status'), /missing boolean ok/);

  const refused = createHarness({
    post: async () => ({ data: { ok: false, error: { message: 'not authorized' } } }),
  });
  const result = await refused.client.executeCommand('/status');
  assert.equal(result.ok, false);
  assert.equal(result.error.message, 'not authorized');
});


test('positive command acknowledgement without completion evidence fails closed', async () => {
  for (const data of [
    { ok: true }, { ok: true, result: 'accepted' }, { ok: true, completed: false },
  ]) {
    const { client } = createHarness({ post: async () => ({ data }) });
    await assert.rejects(client.executeCommand('/status'), /did not confirm command execution completion/);
  }
});

test('command success requires an explicit completed state', async () => {
  const { client } = createHarness({
    post: async () => ({ data: { ok: true, completed: true, output: 'done' } }),
  });
  const result = await client.executeCommand('/status');
  assert.equal(result.ok, true);
  assert.equal(result.completed, true);
  assert.equal(result.output, 'done');
});

test('valid stopped command remains paused, with one-based integer line', async () => {
  const { client } = createHarness({
    post: async () => ({ data: { ok: true, stopped: true, line: 9 } }),
  });
  const result = await client.executeCommand('/status');
  assert.equal(result.stopped, true);
  assert.notEqual(result.completed, true);
  assert.equal(result.line, 9);
  for (const line of [undefined, 0, -1, 1.5, '8', Number.MAX_SAFE_INTEGER + 1]) {
    const invalid = createHarness({
      post: async () => ({ data: { ok: true, stopped: true, line } }),
    });
    await assert.rejects(invalid.client.executeCommand('/status'), /invalid stopped line/);
  }
});

test('command responses with invalid or contradictory state flags fail closed', async () => {
  for (const data of [
    { ok: true, completed: true, stopped: true },
    { ok: true, completed: true, stopped: 'false' },
    { ok: true, stopped: 'true', line: 3 },
  ]) {
    const { client } = createHarness({ post: async () => ({ data }) });
    await assert.rejects(client.executeCommand('/status'), /Contradictory|invalid execution flags/);
  }
});

test('empty NBCL commands are rejected locally before any request', async () => {
  const { client, requests } = createHarness();
  for (const command of ['', '   ', '\t\n']) {
    await assert.rejects(client.executeCommand(command), /empty NBCL command/);
  }
  assert.equal(requests.length, 0);
});

test('file debugger stops require a valid one-based line and boolean flags', async () => {
  for (const data of [
    { ok: true, stopped: true }, { ok: true, stopped: true, line: -3 },
    { ok: true, stopped: true, line: '3' }, { ok: true, completed: 'true' },
  ]) {
    const { client } = createHarness({ post: async () => ({ data }) });
    await assert.rejects(client.executeFile('main.nbcl'), /invalid stopped line|invalid execution flags/);
  }
});

test('debug control actions require explicit positive backend acknowledgement', async () => {
  const negative = createHarness({
    post: async () => ({ data: { ok: false, error: { message: 'step refused' } } }),
  });
  await assert.rejects(negative.client.stepInto(), /did not positively acknowledge/);

  const ambiguous = createHarness({ post: async () => ({ data: {} }) });
  await assert.rejects(ambiguous.client.continue(), /did not positively acknowledge/);

  const successful = createHarness({ post: async () => ({ data: { ok: true } }) });
  await successful.client.pause();
});

test('missing stack frames or variables cannot be confused with empty debug state', async () => {
  const malformed = createHarness({ get: async () => ({ data: {} }) });
  await assert.rejects(malformed.client.getStackTrace(), /expected frames array/);
  await assert.rejects(malformed.client.getVariables('local'), /expected variables object/);

  const valid = createHarness({
    get: async (endpoint) => endpoint === '/debug/stack'
      ? { data: { frames: [] } }
      : { data: { variables: {} } },
  });
  assert.equal((await valid.client.getStackTrace()).length, 0);
  assert.equal(Object.keys(await valid.client.getVariables('local')).length, 0);
});

test('evaluate requires a result property, including a legitimate null result', async () => {
  const missing = createHarness({ post: async () => ({ data: { ok: true } }) });
  await assert.rejects(missing.client.evaluate('expression'), /missing result/);

  const valid = createHarness({ post: async () => ({ data: { result: null } }) });
  assert.equal(await valid.client.evaluate('expression'), null);
});

test('status and introspection reject unavailable or negative response envelopes', async () => {
  const empty = createHarness({ get: async () => ({ data: null }) });
  await assert.rejects(empty.client.getStatus(), /expected an object/);

  const rejected = createHarness({
    post: async () => ({ data: { ok: false, error: { message: 'forbidden' } } }),
  });
  await assert.rejects(rejected.client.introspect('system'), /forbidden/);
});

test('the NBOS client refuses all requests until a compatible endpoint is explicitly chosen', async () => {
  const { client, requests } = createHarness({ endpoint: '' });
  await assert.rejects(client.boot({ mode: 'Sentio' }), /NBOS endpoint is not configured/);
  await assert.rejects(client.executeCommand('/status'), /NBOS endpoint is not configured/);
  await assert.rejects(client.getStatus(), /NBOS endpoint is not configured/);
  await assert.rejects(client.getStackTrace(), /NBOS endpoint is not configured/);
  assert.equal(requests.length, 0);
  assert.equal(client.isConnected(), false);
});

test('malformed, remote HTTP and embedded-credential URLs cannot receive NBCL data', async () => {
  for (const endpoint of [
    'not a url', 'ftp://127.0.0.1:9001', 'http://example.org:9001',
    'http://user:pass@localhost:9999', 'http://localhost:8000/api',
    'http://localhost:8000/?token=test', 'http://localhost:8000/#frag',
    'http://0.0.0.0:9001',
  ]) {
    const { client, requests } = createHarness({ endpoint });
    await assert.rejects(client.executeCommand('/execute sensitive source'), /Invalid NBOS endpoint|Invalid neuralblitz.nbosEndpoint/);
    assert.equal(requests.length, 0, 'No traffic must be sent to invalid endpoint: ' + endpoint);
  }
});

test('only explicit loopback HTTP or clean HTTPS endpoints are allowed', async () => {
  for (const endpoint of ['http://127.0.0.1:8765', 'http://localhost:8765', 'http://[::1]:8765', 'https://nbos.example.org']) {
    const { client, requests } = createHarness({
      endpoint,
      post: async () => ({ data: { ok: true, completed: true } }),
    });
    const result = await client.executeCommand('/status');
    assert.equal(result.completed, true);
    assert.equal(requests.length, 2);
    assert.equal(requests[0].endpoint, '/nbos/v1/capabilities');
    assert.equal(requests[1].endpoint, '/execute');
    assert.equal(requests[0].config.baseURL, new URL(endpoint).origin);
    assert.equal(requests[1].config.baseURL, new URL(endpoint).origin);
  }
});


test('all NBOS operations probe capabilities before sending executable or source data', async () => {
  const h = createHarness({
    post: async () => ({ data: { ok: true, completed: true } }),
  });
  await h.client.executeCommand('private NBCL source');
  assert.deepEqual(h.requests.map(x => x.endpoint), [
    '/nbos/v1/capabilities', '/execute',
  ]);
  assert.equal(h.requests[0].method, 'GET');
  assert.equal(h.requests[1].method, 'POST');
  assert.equal(h.requests[1].body.command, 'private NBCL source');
});

test('explicit negative or malformed capability responses never receive commands', async () => {
  const cases = [
    { protocol: 'nbos/1', compatible: false, operations: [] },
    { protocol: 'nbos/0', compatible: true, operations: ['POST /execute'] },
    { protocol: 'nbos/1', compatible: true, operations: null },
    { protocol: 'nbos/1', compatible: 'true', operations: ['POST /execute'] },
    { protocol: 'nbos/1', compatible: true, operations: ['GET /status'] },
    null,
    [],
  ];
  for (const capabilityResponse of cases) {
    const h = createHarness({ capabilityResponse });
    await assert.rejects(
      h.client.executeCommand('sensitive source'),
      /not compatible|malformed|does not advertise/,
    );
    assert.deepEqual(h.requests.map(x => x.endpoint), ['/nbos/v1/capabilities']);
  }
});

test('command-only service cannot receive file paths even though /execute is advertised', async () => {
  const h = createHarness({
    capabilityResponse: {
      protocol: 'nbos/1', compatible: true,
      operations: ['POST /execute'],
      execution_modes: ['command'],
    },
    post: async () => ({ data: { ok: true, completed: true } }),
  });
  await assert.rejects(
    h.client.executeFile('/private/workspace/program.nbcl'),
    /does not advertise file execution/,
  );
  assert.deepEqual(h.requests.map(x => x.endpoint), ['/nbos/v1/capabilities']);
  const result = await h.client.executeCommand('/status');
  assert.equal(result.ok, true);
  assert.equal(result.completed, true);
  assert.deepEqual(h.requests.map(x => x.endpoint), [
    '/nbos/v1/capabilities', '/nbos/v1/capabilities', '/execute',
  ]);
});

test('file-only service cannot receive command source unless explicitly authorized', async () => {
  const h = createHarness({
    capabilityResponse: {
      protocol: 'nbos/1', compatible: true,
      operations: ['POST /execute'],
      execution_modes: ['file'],
    },
  });
  await assert.rejects(
    h.client.executeCommand('sensitive NBCL command'),
    /does not advertise command execution/,
  );
  assert.deepEqual(h.requests.map(x => x.endpoint), ['/nbos/v1/capabilities']);
  await assert.rejects(
    h.client.executeFile('demo.nbcl'),
    /did not confirm execution completion/,
  );
  assert.deepEqual(h.requests.map(x => x.endpoint), [
    '/nbos/v1/capabilities', '/nbos/v1/capabilities', '/execute',
  ]);
});

test('missing, invalid and unknown execution mode declarations fail closed', async () => {
  for (const execution_modes of [
    undefined, null, 'file', [], ['command', 1],
    ['legacy'], ['command', 'file', 'unknown'],
  ]) {
    const h = createHarness({
      capabilityResponse: {
        protocol: 'nbos/1', compatible: true,
        operations: ['POST /execute'],
        execution_modes,
      },
    });
    await assert.rejects(
      h.client.executeCommand('private code'),
      /valid execution modes|does not advertise command execution/,
    );
    assert.deepEqual(h.requests.map(x => x.endpoint), ['/nbos/v1/capabilities']);
  }
});


test('source mode transmits only inline source after explicit mode preflight', async () => {
  const program = '# local\n/calc --a=1 --op=add --b=2';
  const h = createHarness({
    capabilityResponse: {
      protocol: 'nbos/1', compatible: true,
      operations: ['POST /execute'],
      execution_modes: ['command', 'source'],
    },
    post: async () => ({
      data: {
        ok: true, completed: true, instruction_count: 1,
        steps: [{ line: 2, command: '/calc', result: { value: 3 } }],
      },
    }),
  });
  const result = await h.client.executeSource(program);
  assert.equal(result.completed, true);
  assert.equal(result.instruction_count, 1);
  assert.deepEqual(h.requests.map(r => r.endpoint),
    ['/nbos/v1/capabilities', '/execute']);
  assert.equal(h.requests[1].body.source, program);
  assert.equal(h.requests[1].body.program, undefined);
  await assert.rejects(h.client.executeFile('/private/data.nbcl'), /does not advertise file execution/);
  assert.deepEqual(h.requests.map(r => r.endpoint),
    ['/nbos/v1/capabilities', '/execute', '/nbos/v1/capabilities']);
});

test('source-mode preflight refuses payloads to command-only server', async () => {
  const h = createHarness({
    capabilityResponse: {
      protocol: 'nbos/1', compatible: true,
      operations: ['POST /execute'],
      execution_modes: ['command'],
    },
  });
  await assert.rejects(h.client.executeSource('/status\n/help'), /does not advertise source execution/);
  assert.deepEqual(h.requests.map(r => r.endpoint), ['/nbos/v1/capabilities']);
});

test('inline source requires independently confirmed per-step completion records', async () => {
  const broken = [
    { ok: true, completed: true },
    { ok: true, completed: false, instruction_count: 1, steps: [{}] },
    { ok: true, completed: true, instruction_count: 0, steps: [] },
    { ok: true, completed: true, instruction_count: 1, steps: [] },
    { ok: true, completed: true, instruction_count: 1, steps: [null] },
    { ok: true, completed: true, instruction_count: 1,
      steps: [{ line: 0, command: '/status', result: {} }] },
    { ok: true, completed: true, instruction_count: 1,
      steps: [{ line: 1.5, command: '/status', result: {} }] },
    { ok: true, completed: true, instruction_count: 1,
      steps: [{ line: 1, command: '/status' }] },
    { ok: 'true', completed: true },
  ];
  for (const body of broken) {
    const h = createHarness({ post: async () => ({ data: body }) });
    await assert.rejects(h.client.executeSource('/status\n/help'), /source response|source program completion/);
  }
});

test('source refuses empty and overlong programs without any network traffic', async () => {
  const h = createHarness();
  for (const source of ['', ' \n ', 'x'.repeat(4097)]) {
    await assert.rejects(h.client.executeSource(source), /empty NBCL source|4096-character/);
  }
  assert.equal(h.requests.length, 0);
});

test('capability restrictions are per operation and cannot be bypassed', async () => {
  const h = createHarness({
    capabilityResponse: {
      protocol: 'nbos/1', compatible: true, operations: ['GET /status'],
    },
    get: async () => ({ data: { ok: true } }),
  });
  assert.equal((await h.client.getStatus()).ok, true);
  await assert.rejects(h.client.boot({ mode: 'Sentio' }), /does not advertise POST \/boot/);
  assert.deepEqual(h.requests.map(x => x.endpoint), [
    '/nbos/v1/capabilities', '/status', '/nbos/v1/capabilities',
  ]);
});

test('capability discovery is repeated after a backend contract changes', async () => {
  let supported = true;
  const h = createHarness({
    capabilityResponse: {
      protocol: 'nbos/1', compatible: true, operations: ['POST /execute'],
      execution_modes: ['command'],
    },
    post: async () => {
      supported = false;
      return { data: { ok: true, completed: true } };
    },
  });
  await h.client.executeCommand('first');
  // Replace capability probe implementation by modifying the mock's raw method:
  h.client.disconnect();
  assert.equal(supported, false);
  assert.equal(h.requests.filter(x => x.endpoint === '/nbos/v1/capabilities').length, 1);
  await h.client.executeCommand('second');
  assert.equal(h.requests.filter(x => x.endpoint === '/nbos/v1/capabilities').length, 2);
});

test('the published VS Code settings do not assume port 8080 is an NBOS service', () => {
  const manifest = JSON.parse(fs.readFileSync(path.join(__dirname, '../package.json'), 'utf8'));
  const property = manifest.contributes.configuration.properties['neuralblitz.nbosEndpoint'];
  assert.equal(property.default, '');
  assert.match(property.description, /compatible NBOS backend/);
});

test('NBOS Authorization comes only from SecretStorage and never from plaintext settings', async () => {
  const { secrets, tokenKey, interceptRequest } = createHarness();
  assert.equal(tokenKey, 'nbos.authToken');
  let headers = (await interceptRequest({ headers: {} })).headers;
  assert.equal(headers.Authorization, undefined);
  await secrets.store(tokenKey, 'test-only-secret-irreversible-placeholder');
  headers = (await interceptRequest({ headers: {} })).headers;
  assert.equal(headers.Authorization, 'Bearer test-only-secret-irreversible-placeholder');
  await secrets.delete(tokenKey);
  headers = (await interceptRequest({ headers: {} })).headers;
  assert.equal(headers.Authorization, undefined);
});

test('workspace and folder endpoints cannot redirect authentication secrets', async () => {
  for (const endpointScope of ['workspace', 'folder']) {
    const { client, requests, secrets, tokenKey } = createHarness({
      endpoint: 'https://untrusted.example.org', endpointScope,
    });
    await secrets.store(tokenKey, 'test-only-stored-token');
    await assert.rejects(client.executeCommand('secret example'), /User settings, not workspace settings/);
    assert.equal(requests.length, 0);
  }
});

test('reference session operations use explicit wildcard contracts and no secret in payload', async () => {
  const sessionId = 'a'.repeat(24);
  const secret = 'z'.repeat(43);
  const h = createHarness({
    post: async (path, body) => {
      assert.equal(path, '/sessions');
      assert.deepEqual(JSON.parse(JSON.stringify(body)), { ttl_seconds: 120 });
      return { data: {
        session_id: sessionId, session_token: secret,
        version: 0, expires_in_seconds: 120, max_active_sessions: 32,
      } };
    },
    request: async options => {
      assert.equal(options.headers['X-NBOS-Session-Token'], secret);
      if (options.method === 'GET') {
        return { status: 200, data: {
          session_id: sessionId, version: 0, expires_in_seconds: 118,
          registers: {},
        } };
      }
      if (options.method === 'DELETE') return { status: 204 };
      if (options.method === 'POST') {
        assert.deepEqual(JSON.parse(JSON.stringify(options.data)), {
          source: '/local.set --name=x --value=11', expected_version: 0,
        });
        return { status: 200, data: {
          ok: true, completed: true, session_id: sessionId, version: 1,
          instruction_count: 1,
          steps: [{ line: 1, command: '/local.set', result: { value: 11 } }],
          final_locals: { x: 11 },
        } };
      }
      throw new Error('Unexpected method');
    },
  });
  const lease = await h.client.createReferenceSession(120);
  assert.equal(lease.session_id, sessionId);
  assert.equal(lease.session_token, secret);
  const info = await h.client.getReferenceSession(lease);
  assert.equal(info.version, 0);
  const result = await h.client.executeReferenceSession(
    lease, '/local.set --name=x --value=11', 0,
  );
  assert.equal(result.version, 1);
  assert.equal(result.final_locals.x, 11);
  await h.client.revokeReferenceSession(lease);
  assert.deepEqual(h.requests.map(x => x.endpoint), [
    '/nbos/v1/capabilities', '/sessions',
    '/nbos/v1/capabilities', '/sessions/' + sessionId,
    '/nbos/v1/capabilities', '/sessions/' + sessionId + '/execute',
    '/nbos/v1/capabilities', '/sessions/' + sessionId,
  ]);
  assert.ok(h.requests.every(x => !JSON.stringify(x.body || {}).includes(secret)));
  assert.ok(h.requests.filter(x => x.endpoint === '/nbos/v1/capabilities')
    .every(x => !JSON.stringify(x.config || {}).includes(secret)));
});

test('reference session refuses invalid lease and input before contacting server', async () => {
  const h = createHarness();
  const lease = { session_id: 'a'.repeat(24), session_token: 'b'.repeat(43) };
  await assert.rejects(
    h.client.getReferenceSession({ ...lease, session_id: '../unsafe' }),
    /Invalid NBOS reference session lease/,
  );
  await assert.rejects(
    h.client.revokeReferenceSession({ ...lease, session_token: 'short' }),
    /Invalid NBOS reference session lease/,
  );
  for (const ttl of [0, 29, 901, NaN, 30.5]) {
    await assert.rejects(h.client.createReferenceSession(ttl),
      /Invalid NBOS reference session TTL/);
  }
  await assert.rejects(h.client.executeReferenceSession(lease, '', 0),
    /Invalid bounded NBCL session source/);
  await assert.rejects(h.client.executeReferenceSession(lease, '/status', -1),
    /Invalid NBOS expected session version/);
  assert.equal(h.requests.length, 0);
});

test('missing wildcard capability prevents transmitting independent session secret', async () => {
  const id = 'a'.repeat(24), secret = 'z'.repeat(43);
  const h = createHarness({
    capabilityResponse: {
      protocol: 'nbos/1', compatible: true, operations: ['POST /sessions'],
    },
  });
  await assert.rejects(h.client.getReferenceSession({
    session_id: id, session_token: secret,
  }), /does not advertise GET \/sessions\/\*/);
  assert.deepEqual(h.requests.map(x => x.endpoint), ['/nbos/v1/capabilities']);
});

test('session execution rejects false completion and mismatched versions', async () => {
  const lease = { session_id: 'a'.repeat(24), session_token: 'z'.repeat(43) };
  const broken = [
    { ok: true, completed: false },
    { ok: true, completed: true, session_id: lease.session_id,
      version: 7, instruction_count: 1,
      steps: [{ line: 1, command: '/status', result: {} }], final_locals: {} },
    { ok: true, completed: true, session_id: lease.session_id,
      version: 1, instruction_count: 1,
      steps: [], final_locals: {} },
    { ok: true, completed: true, session_id: lease.session_id,
      version: 1, instruction_count: 1,
      steps: [{ line: 1, command: '/status' }], final_locals: {} },
    { ok: true, completed: true, session_id: lease.session_id,
      version: 1, instruction_count: 1,
      steps: [{ line: 1, command: '/status', result: {} }],
      final_locals: { x: 1000001 } },
  ];
  for (const data of broken) {
    const h = createHarness({ request: async () => ({ status: 200, data }) });
    await assert.rejects(
      h.client.executeReferenceSession(lease, '/status', 0),
      /Malformed NBOS session completion evidence/,
    );
    assert.deepEqual(h.requests.map(x => x.endpoint), [
      '/nbos/v1/capabilities', '/sessions/' + lease.session_id + '/execute',
    ]);
  }
});

test('session execution rejects contradictory stopped evidence', async () => {
  const lease = {session_id:'a'.repeat(24),session_token:'z'.repeat(43)};
  for (const stopped of [true, 'false', 0]) {
    const h = createHarness({request:async()=>({status:200,data:{
      ok:true, completed:true, stopped, session_id:lease.session_id, version:1,
      instruction_count:1,steps:[{line:1,command:'/status',result:{}}],final_locals:{}
    }})});
    await assert.rejects(h.client.executeReferenceSession(lease,'/status',0),
      /Malformed NBOS session completion evidence/);
test('language-scoped workspace endpoint overrides are refused before network I/O', async () => {
  for (const endpointScope of ['language-workspace', 'language-folder']) {
    const h = createHarness({endpointScope});
    await assert.rejects(h.client.getStatus(), /User settings/);
    assert.equal(h.requests.length, 0);
  }
});