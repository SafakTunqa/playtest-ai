const byId = (id) => document.getElementById(id);
const escapeHtml = (value) => String(value ?? '').replace(/[&<>"']/g, (char) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[char]);
let selected = null;
let groups = [];
let requestNumber = 0;

async function telemetry(path = '', options) {
  const response = await fetch('/api/telemetry' + path, options);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(body.detail) ? body.detail.map((error) => error.loc.slice(1).join('.')).join(', ') : '';
    throw new Error(typeof body.detail === 'string' ? body.detail
      : detail ? 'Geçersiz alanlar · ' + detail : 'İşlem tamamlanamadı.');
  }
  return body;
}

function notice(message, error = false) {
  byId('unity-notice').textContent = message;
  byId('unity-notice').classList.toggle('error', error);
}

function renderList() {
  byId('unity-list').innerHTML = groups.map((item) => {
    const active = item.id === selected;
    return '<button type="button" class="list-item ' + (active ? 'selected' : '') + '" aria-pressed="' + active + '" data-group="' + escapeHtml(item.id) +
      '"><span class="list-title">' + escapeHtml(item.kind) + '</span><span class="list-meta">' + escapeHtml(item.frame || 'Metot bilgisi yok') +
      '</span><span class="list-meta">' + escapeHtml(item.project) + ' · ' + (item.capture_kind === 'archive' ? 'Arşiv' : escapeHtml(item.source)) +
      ' · ' + item.occurrences + ' tekrar</span></button>';
  }).join('') || '<p class="empty">Henüz hata kaydı yok.</p>';
}

function renderDetail(item) {
  const evidenceNumbers = new Map(item.examples.map((example, index) => [example.id, index + 1]));
  const table = item.builds.map((row) => '<tr><th scope="row">' + escapeHtml(row.build) + '</th><td>' + escapeHtml(row.scenario) +
    '<br><small>' + escapeHtml(row.platform) + '</small></td><td>' + row.affected + ' / ' + row.runs +
    '</td><td>' + row.occurrences + (row.dropped ? ' <small>(eksik kayıt var)</small>' : '') + '</td></tr>').join('');
  const examples = item.examples.map((example, index) => '<li><span class="chip">Kanıt ' + (index + 1) + ' · ' + escapeHtml(example.build) +
    '</span><pre>' + escapeHtml(example.message) + '</pre></li>').join('');
  const summary = item.summary
    ? '<p>' + escapeHtml(item.summary.observation) + '</p><p><strong>Sonraki kontrol</strong> ' + escapeHtml(item.summary.next_check) +
      '</p><small>Kanıt ' + item.summary.evidence_ids.map((id) => evidenceNumbers.get(id)).join(', ') + '</small>'
    : item.summary_enabled ? '<button type="button" class="secondary" id="make-summary">OpenAI ile özetle</button>'
      : '<p class="muted">OpenAI özeti için sunucuya API anahtarı ekle.</p>';
  byId('unity-detail').innerHTML = '<div class="detail-heading"><div class="detail-meta">' + escapeHtml(item.project) + ' · ' +
    (item.capture_kind === 'archive' ? 'Arşiv kaydı' : escapeHtml(item.source)) + '</div><h2>' + escapeHtml(item.kind) + '</h2><p>' + escapeHtml(item.frame || 'Metot bilgisi yok') +
    '</p></div><h3>Sürüm karşılaştırması</h3><div class="unity-table-wrap"><table class="unity-table"><thead><tr><th>Sürüm</th>' +
    '<th>Senaryo</th><th>Hatalı / toplam</th><th>Tekrar</th></tr></thead><tbody>' + table +
    '</tbody></table></div><h3>Log kayıtları</h3><ol class="unity-evidence">' + examples +
    '</ol><section class="unity-summary"><h3>Hata özeti</h3>' + summary + '</section>';
}

async function showGroup(id) {
  const current = ++requestNumber;
  selected = id;
  renderList();
  if (!id) {
    byId('unity-detail').innerHTML = '<p class="empty">Unity’den dışa aktardığın bir JSON oturumu yükle. Aynı senaryonun hatasız oturumlarını da ekleyebilirsin.</p>';
    return;
  }
  const item = await telemetry('/issues/' + id);
  if (current === requestNumber) renderDetail(item);
}

async function refresh() {
  const filter = byId('project-filter');
  const project = filter.value;
  const data = await telemetry(project ? '?project=' + encodeURIComponent(project) : '');
  filter.innerHTML = '<option value="">Tüm oyunlar</option>' + data.projects.map((name) => '<option>' + escapeHtml(name) + '</option>').join('');
  filter.value = project;
  groups = data.groups;
  const current = groups.some((group) => group.id === selected) ? selected : groups[0]?.id;
  byId('unity-count').textContent = groups.length;
  byId('unity-metrics').innerHTML = [['İçe aktarılan kayıt', data.runs], ['Gösterilen hata grubu', groups.length],
    ['Kaydedilen tekrar', groups.reduce((total, group) => total + group.occurrences, 0)]]
    .map(([label, count]) => '<div class="metric"><span>' + label + '</span><strong>' + count + '</strong></div>').join('');
  await showGroup(current);
}

function showError(error) {
  notice(error.message, true);
}

byId('unity-list').onclick = (event) => {
  const button = event.target.closest('[data-group]');
  if (button) showGroup(button.dataset.group).catch(showError);
};
byId('project-filter').onchange = () => refresh().catch(showError);
byId('refresh-unity').onclick = () => refresh().catch(showError);
byId('import-unity').onclick = () => byId('unity-files').click();
byId('unity-files').onchange = async (event) => {
  const button = byId('import-unity');
  button.disabled = true;
  let imported = 0;
  const errors = [];
  for (const file of event.target.files) {
    try {
      if (file.size > 4_000_000) throw new Error('Dosya 4 MB sınırını aşıyor.');
      const payload = JSON.parse(await file.text());
      await telemetry('/runs', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)});
      imported++;
    } catch (error) {
      errors.push(file.name + ' · ' + error.message);
    }
  }
  event.target.value = '';
  button.disabled = false;
  byId('project-filter').value = '';
  await refresh().catch(showError);
  notice(imported + ' oturum işlendi.' + (errors.length ? ' ' + errors.join(' | ') : ''), Boolean(errors.length));
};
byId('unity-detail').onclick = async (event) => {
  if (event.target.id !== 'make-summary') return;
  const button = event.target;
  const id = selected;
  button.disabled = true;
  notice('Özet hazırlanıyor…');
  try {
    await telemetry('/issues/' + id + '/summary', {method: 'POST'});
    if (selected === id) await showGroup(id);
    notice('');
  } catch (error) {
    showError(error);
  } finally {
    button.disabled = false;
  }
};
refresh().catch(showError);
