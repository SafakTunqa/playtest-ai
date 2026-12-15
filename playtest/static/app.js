const $ = (id) => document.getElementById(id);
const statuses = {
  queued: 'Sırada', processing: 'Eşleşme aranıyor', ready: 'İncelemeye hazır', failed: 'Eşleşme aranamadı',
  reviewed: 'İncelendi', open: 'Açık', resolved: 'Düzeltildi', reopened: 'Yeniden açıldı',
};
const events = { created: 'Hata kaydı açıldı', linked: 'Test raporu bağlandı', resolved: 'Düzeltildi', reopened: 'Hata yeniden açıldı' };
const state = { view: 'reports', selection: { reports: null, issues: null }, dashboard: null, timer: null, loading: false };
const date = new Intl.DateTimeFormat('tr-TR', { dateStyle: 'medium', timeStyle: 'short' });
const html = (value) => String(value ?? '').replace(/[&<>"']/g, (char) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[char]);
const chip = (status) => `<span class="chip ${html(status)}">${html(statuses[status])}</span>`;
const busy = (report) => ['queued', 'processing'].includes(report.status);
const json = (value) => ({ headers: { 'Content-Type': 'application/json' }, method: 'POST', body: JSON.stringify(value) });

async function api(path, options) {
  const response = await fetch(`/api/${path}`, options);
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    throw new Error(typeof result.detail === 'string' ? result.detail : 'İşlem tamamlanamadı. Bilgileri kontrol edip tekrar dene.');
  }
  return response.json();
}

function notify(message, error = false) {
  $('notice').textContent = message;
  $('notice').classList.toggle('error', error);
}

function renderMetrics({ report_counts: reports, issue_counts: issues }) {
  const stats = [
    ['İncelemeye hazır', (reports.ready ?? 0) + (reports.failed ?? 0)],
    ['Açık hatalar', (issues.open ?? 0) + (issues.reopened ?? 0)],
    ['Yeniden açılanlar', issues.reopened ?? 0],
  ];
  $('metrics').innerHTML = stats.map(([label, count], index) => `<div class="metric ${index === 2 ? 'accent' : ''}"><span>${label}</span><strong>${count}</strong></div>`).join('');
}

function renderList() {
  const all = state.dashboard?.[state.view] ?? [];
  const term = $('search').value.trim().toLocaleLowerCase('tr');
  const items = all.filter((item) => `${item.title} ${item.build ?? item.first_build} ${item.fixed_build ?? ''}`.toLocaleLowerCase('tr').includes(term));
  $('list-count').textContent = items.length;
  $('item-list').innerHTML = items.map((item) => {
    const selected = item.id === state.selection[state.view];
    return `<button type="button" class="list-item ${selected ? 'selected' : ''}" data-select="${html(item.id)}" aria-pressed="${selected}">
      <span class="list-title">${html(item.title)}</span>
      <span class="list-meta">${chip(item.status)} <span>v${html(item.build ?? item.first_build)}</span>${item.platform ? `<span>· ${html(item.platform)}</span>` : ''}</span></button>`;
  }).join('') || '<p class="empty">Gösterilecek kayıt yok.</p>';
}

function renderReport(report) {
  const issues = new Map(state.dashboard.issues.map((issue) => [issue.id, issue]));
  const heading = `<div class="detail-heading"><div class="detail-meta">${chip(report.status)}<span>v${html(report.build)} · ${html(report.platform)}</span></div>
    <h2>${html(report.title)}</h2><p>${html(report.description)}</p></div>`;
  if (busy(report)) return `${heading}<p class="muted">Rapor işlendikten sonra öneriler burada görünecek.</p>`;
  if (report.status === 'reviewed') {
    return `${heading}<div class="actions"><button type="button" class="secondary" data-open-issue="${html(report.issue_id)}">Bağlı hata kaydını aç ↗</button></div>`;
  }

  const suggestions = report.suggestions.map((suggestion) => {
    const issue = issues.get(suggestion.issue_id);
    if (!issue) return '';
    const pastFix = issue.fixed_build && issue.status === 'resolved' && compareVersions(report.build, issue.fixed_build) > 0;
    return `<article class="suggestion"><div class="suggest-top"><strong>${html(issue.title)}</strong>${chip(issue.status)}</div>
      <p>${html(suggestion.reason)}${pastFix ? ` · v${html(issue.fixed_build)} sonrasında bildirildi` : ''}</p>
      ${suggestion.report_quote ? `<q class="quote">${html(suggestion.report_quote)}</q><q class="quote">${html(suggestion.issue_quote)}</q>` : ''}
      <button type="button" class="secondary" data-link="${html(issue.id)}">${pastFix ? 'Onayla ve yeniden aç' : 'Bu hataya bağla'}</button></article>`;
  }).join('');
  const options = state.dashboard.issues.map((issue) => `<option value="${html(issue.id)}">${html(issue.title)}</option>`).join('');
  const mode = report.match_mode === 'openai' ? 'OpenAI' : report.match_mode === 'local' ? 'Yerel eşleştirme' : '';
  const manual = options ? `<details><summary class="muted">Mevcut bir hatayı elle seç</summary><form id="manual-link" class="resolve">
    <label>Hata kaydı<select name="issue" required><option value="">Hata seç</option>${options}</select></label><button class="secondary">Bağla</button></form></details>` : '';
  return `${heading}<div class="match-header"><h3>Olası eşleşmeler</h3><small>${mode}</small></div>
    ${suggestions || `<p class="muted">${report.status === 'failed' ? 'Otomatik eşleştirme tamamlanamadı.' : 'Olası bir eşleşme bulunamadı.'}</p>`}
    ${manual}<div class="actions"><button type="button" class="secondary" data-create>Yeni hata kaydı aç</button>
    ${report.status === 'failed' ? '<button type="button" class="secondary" data-retry>Tekrar dene</button>' : ''}</div>`;
}

function compareVersions(left, right) {
  const a = left.split('.').map(Number);
  const b = right.split('.').map(Number);
  return a[0] - b[0] || a[1] - b[1] || a[2] - b[2];
}

function renderIssue(issue) {
  return `<div class="detail-heading"><div class="detail-meta">${chip(issue.status)}<span>İlk görüldüğü sürüm v${html(issue.first_build)}</span>
    ${issue.fixed_build ? `<span>· Son düzeltme v${html(issue.fixed_build)}</span>` : ''}</div><h2>${html(issue.title)}</h2><p>${html(issue.description)}</p></div>
    <h3>Sürüm geçmişi</h3><ul class="history">${issue.history.map((event) => `<li><strong>${html(events[event.kind])}</strong>
    <span class="chip">v${html(event.build)}</span><time datetime="${html(event.created_at)}">${html(date.format(new Date(event.created_at)))}</time></li>`).join('')}</ul>
    ${issue.status === 'resolved' ? '' : `<form id="resolve-issue" class="resolve"><label>Düzeltme sürümü<input name="build" required placeholder="1.3.1"></label><button class="secondary">Düzeltildi olarak işaretle</button></form>`}`;
}

async function showSelection() {
  const view = state.view;
  const selected = state.selection[view];
  renderList();
  if (!selected) {
    $('detail').innerHTML = '<p class="empty">Ayrıntıları görmek için listeden bir kayıt seç.</p>';
    return;
  }
  try {
    const item = view === 'issues' ? await api(`issues/${selected}`) : state.dashboard.reports.find((report) => report.id === selected);
    if (view !== state.view || selected !== state.selection[view] || !item) return;
    $('detail').innerHTML = view === 'reports' ? renderReport(item) : renderIssue(item);
  } catch (error) {
    if (view === state.view && selected === state.selection[view]) notify(error.message, true);
  }
}

async function refresh() {
  state.dashboard = await api('dashboard');
  for (const view of ['reports', 'issues']) {
    if (!state.dashboard[view].some((item) => item.id === state.selection[view])) {
      state.selection[view] = state.dashboard[view][0]?.id ?? null;
    }
  }
  renderMetrics(state.dashboard);
  await showSelection();
  clearTimeout(state.timer);
  if (state.dashboard.reports.some(busy)) {
    state.timer = setTimeout(() => {
      if (state.loading || $('report-dialog').open) {
        state.timer = setTimeout(() => refresh().catch((error) => notify(error.message, true)), 1200);
        return;
      }
      refresh().catch((error) => notify(error.message, true));
    }, 1200);
  }
}

function changeView(view) {
  state.view = view;
  $('search').value = '';
  const inbox = view === 'reports';
  $('page-title').textContent = inbox ? 'Test raporları' : 'Hata kayıtları';
  $('page-intro').textContent = inbox ? 'Yeni bildirimleri incele ve hataları sürümlere göre takip et.' : 'Hataların hangi sürümlerde görüldüğünü ve düzeltildiğini incele.';
  $('list-title').textContent = inbox ? 'Gelen raporlar' : 'Kayıtlı hatalar';
  for (const name of ['reports', 'issues']) {
    const button = $(`${name}-nav`);
    button.classList.toggle('active', name === view);
    if (name === view) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  }
  if (state.dashboard) showSelection();
}

async function action(button, work) {
  if (state.loading) return;
  state.loading = true;
  button.disabled = true;
  notify('');
  try {
    await work();
    await refresh();
  } catch (error) {
    notify(error.message, true);
  } finally {
    button.disabled = false;
    state.loading = false;
  }
}

function review(button, payload) {
  return action(button, async () => {
    const result = await api(`reports/${state.selection.reports}/review`, json(payload));
    state.selection.issues = result.issue.id;
    notify(`${events[result.event]} · v${result.report.build}`);
  });
}

$('reports-nav').onclick = () => changeView('reports');
$('issues-nav').onclick = () => changeView('issues');
$('search').oninput = renderList;
$('item-list').onclick = (event) => {
  const item = event.target.closest('[data-select]');
  if (item) {
    state.selection[state.view] = item.dataset.select;
    showSelection();
  }
};
$('detail').onclick = (event) => {
  const button = event.target.closest('button');
  if (!button) return;
  if (button.hasAttribute('data-link')) review(button, { action: 'link', issue_id: button.dataset.link });
  if (button.hasAttribute('data-create')) review(button, { action: 'create' });
  if (button.hasAttribute('data-retry')) action(button, () => api(`reports/${state.selection.reports}/retry`, { method: 'POST' }));
  if (button.hasAttribute('data-open-issue')) {
    state.selection.issues = button.dataset.openIssue;
    changeView('issues');
  }
};
$('detail').onsubmit = (event) => {
  event.preventDefault();
  const data = new FormData(event.target);
  if (event.target.id === 'manual-link') review(event.submitter, { action: 'link', issue_id: data.get('issue') });
  if (event.target.id === 'resolve-issue') action(event.submitter, async () => {
    const issue = await api(`issues/${state.selection.issues}/resolve`, json({ build: data.get('build') }));
    notify(`Düzeltildi · v${issue.fixed_build}`);
  });
};

let submission;
$('new-report').onclick = () => $('report-dialog').showModal();
$('close-dialog').onclick = () => $('report-dialog').close();
$('report-form').onsubmit = async (event) => {
  event.preventDefault();
  const request = json(Object.fromEntries(new FormData(event.target)));
  if (submission?.body !== request.body) submission = { body: request.body, key: crypto.randomUUID() };
  request.headers['Idempotency-Key'] = submission.key;
  const button = $('submit-report');
  button.disabled = true;
  $('form-error').textContent = '';
  try {
    const report = await api('reports', request);
    state.selection.reports = report.id;
    submission = null;
    event.target.reset();
    $('report-dialog').close();
    changeView('reports');
    notify('Rapor işleme sırasına alındı.');
    await refresh();
  } catch (error) {
    if ($('report-dialog').open) $('form-error').textContent = error.message;
    else notify(error.message, true);
  } finally {
    button.disabled = false;
  }
};

Promise.all([api('health'), refresh()]).then(([health]) => {
  $('mode').textContent = health.match_mode === 'openai' ? 'OpenAI bağlı' : 'Yerel eşleştirme';
  $('demo-label').hidden = !health.demo;
}).catch((error) => notify(error.message, true));
