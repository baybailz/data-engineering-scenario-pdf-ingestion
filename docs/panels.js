/* Console tabs for this scenario.
   tabs:    [{key, label, count()}]  in display order
   render:  {key: () => html}        S.tablePanel / S.codePanel are generic
   afterRun(action) -> tab key to show when a run finishes
   toast(action, before, after) -> message after a run */
'use strict';
const cite = v => S.badge(v ? 'cited' : 'not cited', v ? 'b-new' : 'b-dup',
  v ? S.ICO.check : S.ICO.search);
const clip = (t, n) => String(t ?? '').length > n ? `${String(t).slice(0, n - 1)}…` : String(t ?? '');
const pct = v => `${Math.round((v ?? 0) * 100)}%`;
const statusRows = () => (S.D.tables.dim_invoice_status || []);
const quarantined = () => statusRows().filter(r => r.status === 'quarantined');

function incomingPdf(){
  const next = S.D.next;
  if (!next?.name) return `<div class="card"><div class="empty"><div class="big">✦</div>
    <b>Every invoice has been read.</b><br>
    <button class="btn btn-primary" id="resetBtn2">Reset the demo ↺</button></div></div>`;
  const pages = next.pages || [];
  const text = pages[0] || '(no text layer on page 1)';
  return `<div class="card">
    <div class="cardhead"><h2><span class="mono">incoming/${S.esc(next.name)}</span></h2>
      <span class="hint">${pages.length} page${pages.length === 1 ? '' : 's'} ·
        what pdfplumber reads off page 1, before the model sees it</span></div>
    ${S.codePanel(`${next.name} · page 1`, `${text.split('\n').length} lines of text`, text, 'txt', 420)}
    <div class="loadbar">${S.runButton('loadBtn')}</div></div>`;
}

function citationPanel(){
  const rows = S.D.tables.dim_field_citation || [];
  const body = rows.map(r => `<tr${r.is_verified ? '' : ' class="rowdup"'}>
    <td class="mono faded">${S.esc(r.source_file)}</td>
    <td class="mono"><b>${S.esc(r.field)}</b></td>
    <td>${S.esc(clip(S.fmtCell(r.field_value), 26))}</td>
    <td class="num mono faded">p${S.esc(r.page_number)}</td>
    <td class="mono">${S.esc(clip(r.quote, 40))}</td>
    <td>${cite(r.is_verified)}</td></tr>`).join('');
  return `<div class="card"><div class="cardhead"><h2 class="mono">dim_field_citation</h2>
      <span class="hint">every value the model returned, the page it named, and the text it
        quoted. Highlighted rows are the ones whose quote was not on that page.</span></div>
    <div class="verdicts scrollbox"><table><thead><tr><th>File</th><th>Field</th><th>Value</th>
      <th>Page</th><th>Quote</th><th>Citation</th></tr></thead><tbody>${body}</tbody></table></div></div>`;
}

function quarantinePanel(){
  const rows = quarantined();
  if (!rows.length) return `<div class="card"><div class="cardhead">
    <h2 class="mono">invoice_quarantine</h2><span class="hint">nothing rejected yet</span></div>
    <div class="empty"><div class="big">∅</div>Every invoice read so far had all five
      required fields on the page it cited.</div></div>`;
  const body = rows.map(r => `<tr class="rowdup">
    <td class="mono"><b>${S.esc(r.source_file)}.pdf</b></td>
    <td class="mono">${S.esc(r.failed_field)}</td>
    <td>${S.badge(S.esc(r.reason), 'b-dup')}</td>
    <td>${S.esc(r.detail)}</td></tr>`).join('');
  return `<div class="card"><div class="cardhead"><h2 class="mono">invoice_quarantine</h2>
      <span class="hint">nothing lands on a field that could not be traced to a page</span></div>
    <div class="verdicts"><table><thead><tr><th>File</th><th>Field</th><th>Reason</th>
      <th>Detail</th></tr></thead><tbody>${body}</tbody></table></div></div>`;
}

function scorecardPanel(){
  const card = S.D.scorecard;
  if (!card) return `<div class="card"><div class="empty">Not published yet
    (<span class="mono">docs/data/scorecard.json</span>).</div></div>`;
  const fields = card.fields.map(f => `<tr><td class="mono">${S.esc(f.field)}</td>
    <td>${S.meter(f.accuracy)}</td>
    <td class="num mono faded">${f.correct} / ${f.total}</td></tr>`).join('');
  const rows = card.rows.map(r => `<tr${r.status === r.expected_status ? '' : ' class="rowdup"'}>
    <td class="mono"><b>${S.esc(r.source_file)}.pdf</b></td>
    <td class="num mono faded">${r.pages}</td>
    <td>${S.badge(r.status, r.status === 'landed' ? 'b-new' : 'b-dup')}</td>
    <td class="mono faded">${S.esc(r.expected_status)}</td>
    <td>${S.meter(r.field_accuracy)}</td>
    <td class="num mono faded">${r.citations_verified} / ${r.citations}</td>
    <td class="num mono faded">${r.extract_seconds}s</td></tr>`).join('');
  return `<div class="card"><div class="cardhead"><h2 class="mono">scorecard.json</h2>
      <span class="hint">extracted values against <span class="mono">golden/invoices.json</span>,
        the true value of every field of every invoice · ${S.esc(card.model)}</span></div>
    <div class="verdicts"><table><thead><tr><th>Field</th><th>Accuracy</th><th>Correct</th>
      </tr></thead><tbody>${fields}</tbody></table></div>
    <div class="verdicts scrollbox"><table><thead><tr><th>File</th><th>Pages</th><th>Verdict</th>
      <th>Should be</th><th>Field accuracy</th><th>Cited</th><th>Extract</th></tr></thead>
      <tbody>${rows}</tbody></table></div></div>`;
}

window.PANELS = {
  tabs: [
    {key: 'incoming', label: 'incoming/*.pdf', count: () => S.D.next?.pages?.length || 0},
    {key: 'fact_invoice', label: 'fact_invoice', count: () => (S.D.tables.fact_invoice || []).length},
    {key: 'dim_field_citation', label: 'dim_field_citation', count: () => (S.D.tables.dim_field_citation || []).length},
    {key: 'invoice_quarantine', label: 'invoice_quarantine', count: () => quarantined().length},
    {key: 'scorecard', label: 'scorecard', count: () => S.D.scorecard?.invoices_scored || 0},
  ],
  render: {
    incoming: incomingPdf,
    fact_invoice: () => S.tablePanel('fact_invoice',
      'one row per invoice that landed. Highlighted rows carry a validation flag.',
      {rowClass: r => (r.is_total_consistent && r.all_fields_cited) ? '' : 'rowdup'}),
    dim_field_citation: citationPanel,
    invoice_quarantine: quarantinePanel,
    scorecard: scorecardPanel,
  },
  afterRun: action => action === S.CFG.actions.reset ? 'incoming' : 'fact_invoice',
  toast: (action, before, after) => {
    if (action === S.CFG.actions.reset) return 'Demo reset ↺';
    const parts = [], add = (n, w) => { if (n > 0) parts.push(`<b>${n}</b> ${w}`); };
    add((after.invoices_landed ?? 0) - (before.invoices_landed ?? 0), 'invoice landed');
    add((after.invoices_quarantined ?? 0) - (before.invoices_quarantined ?? 0), 'invoice quarantined');
    add((after.fields_cited ?? 0) - (before.fields_cited ?? 0), 'fields cited');
    return parts.length ? `${parts.join(' · ')} · ${pct(after.citation_verified_rate)} verified`
      : 'Extraction complete';
  },
};
