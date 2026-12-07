// Thin JSON client for the audit API. Every error becomes an AuditApiError with the API's code
// (`{"error": code}`), "network" when the service can't be reached, or "internal".
(function () {
  'use strict';

  class AuditApiError extends Error {
    constructor(status, code) {
      super(code);
      this.status = status;
      this.code = code;
    }
  }

  function create(apiBase) {
    const base = String(apiBase || '').replace(/\/+$/, '');

    async function call(method, path, opts) {
      const { body, token } = opts || {};
      const headers = {};
      if (body !== undefined) headers['Content-Type'] = 'application/json';
      if (token) headers['Authorization'] = 'Bearer ' + token;
      let res;
      try {
        res = await fetch(base + path, {
          method, headers, body: body === undefined ? undefined : JSON.stringify(body),
        });
      } catch (e) {
        throw new AuditApiError(0, 'network');
      }
      const text = await res.text().catch(() => '');
      let data = null;
      if (text) {
        try { data = JSON.parse(text); } catch (e) { data = null; }
      }
      if (!res.ok) {
        const code = data && typeof data.error === 'string' ? data.error : 'internal';
        throw new AuditApiError(res.status, code);
      }
      return data;
    }

    const a = (id) => '/audits/' + encodeURIComponent(id);
    return {
      requestCode: (email, lang) => call('POST', '/access/code', { body: { email, lang } }),
      verify: (email, code, partner) => {
        const body = { email, code };
        if (partner) body.partner = partner;
        return call('POST', '/access/verify', { body });
      },
      createAudit: (token, body) => call('POST', '/audits', { body, token }),
      getAudit: (token, id) => call('GET', a(id), { token }),
      answer: (token, id, answer) => call('POST', a(id) + '/answers', { body: { answer }, token }),
      example: (token, id, text) => call('POST', a(id) + '/example', { body: { example_text: text }, token }),
      buildMap: (token, id) => call('POST', a(id) + '/map', { token }),
      report: (token, id, name, company) =>
        call('POST', a(id) + '/report', { body: { name, company, consent: true }, token }),
    };
  }

  window.AuditApi = { create, AuditApiError };
})();
