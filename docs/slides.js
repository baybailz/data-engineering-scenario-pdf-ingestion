/* Slides for this scenario. Each slide: {id, kicker, render() -> html}.
   S exposes the shell helpers and the live data (S.D), config (S.CFG). */
'use strict';
const m = t => `<span class="mono">${t}</span>`;
const pctv = v => `${Math.round((v ?? 0) * 100)}%`;
const two = (inner, cols = '1fr 1fr') => `<div style="display:grid;gap:18px;
  grid-template-columns:${S.isNarrow() ? '1fr' : cols};align-items:start">${inner}</div>`;
const money = v => Number(v).toLocaleString(undefined,
  {minimumFractionDigits: 2, maximumFractionDigits: 2});
const verdict = (heads, body) => `<div class="verdicts scrollbox" style="max-height:458px">
  <table><thead><tr>${heads.map(h => `<th>${h}</th>`).join('')}</tr></thead>
  <tbody>${body}</tbody></table></div>`;

window.SLIDES = [
  {id: 'title', kicker: 'AP · DOCUMENT EXTRACTION', render(){
    const s = S.D.summary || {};
    return `<div class="titleslide">
      <div class="kicker">Scenario walkthrough</div>
      <h2>Invoices arrive as PDFs.<br>They leave as rows with a page number on every field.</h2>
      <div class="stackchips">
        <span class="schip hot">python</span><span class="schip hot">pdfplumber</span>
        <span class="schip">ollama · ${S.esc(s.model || 'qwen2.5:3b')}</span>
        <span class="schip">pytest</span>
        <span class="schip">github actions</span>
      </div>
      <div class="whw"><span class="whw-k">What</span><span>Vendor invoices arrive as PDFs in
        different layouts. Someone has to turn them into rows the accounts-payable system can
        load.</span><span class="whw-k">How</span><span>A small language model reads each PDF and
        must quote the line every value came from. The quote is checked against the page.
        Unverified values are dropped; an invoice missing a required field is set
        aside.</span><span class="whw-k">Why</span><span>Automated document reading is only useful
        if you can prove where each number came from. Here every field carries a page
        number.</span></div>
      <div class="byline">${S.esc(S.CFG.author)}</div>
    </div>`;}},

  {id: 'assumptions', kicker: 'ASSUMPTIONS & STRATEGY', render(){
    return `<h2>Assumptions &amp; strategy</h2>
      <div class="ptsec">What I assumed</div>
      <ul class="pointlist">
        <li><span class="pt">1</span><span><b>This is a service, not a warehouse.</b> It takes a
          folder of PDFs and writes files. It owns no database and joins nothing.</span></li>
        <li><span class="pt">2</span><span><b>The model is a parser, not a source of truth.</b>
          It proposes values; it decides nothing.</span></li>
        <li><span class="pt">3</span><span><b>Every value is checked against the page.</b> Each
          field comes back with a page number and a quote; a quote that is not on that page
          discards the value.</span></li>
        <li><span class="pt">4</span><span><b>The model runs for free.</b> Ollama on
          ${m('ubuntu-latest')}, model blobs cached between runs, no key and no per-page
          price.</span></li>
      </ul>
      <div class="ptsec">How it is built</div>
      <ul class="pointlist">
        <li><span class="pt">1</span><span><b>The outputs are plain CSV.</b> Five files any
          ledger, spreadsheet or warehouse can load. Nothing downstream has to import this
          project.</span></li>
        <li><span class="pt">2</span><span><b>Extraction is durable.</b> A document is read once
          into ${m('state/extracted/*.json')}; the CSVs rebuild from that, so a re-run costs
          nothing and repeats the rows.</span></li>
        <li><span class="pt">3</span><span><b>Rejects are data.</b> ${m('quarantine.csv')} holds
          the file, the field, the reason and the offending quote.</span></li>
        <li><span class="pt">4</span><span><b>The tests run without a model.</b> The check is pure
          Python and the model call is stubbed, so CI is a minute and never pulls
          2&nbsp;GB.</span></li>
      </ul>`;}},

  {id: 'arch', kicker: 'THE ARCHITECTURE', render(){
    return `<h2>The architecture</h2>
      <p class="lead">Run dispatches a GitHub Actions workflow: Ollama starts on the runner,
        Python extracts one PDF, checks every value against the page it was quoted from, writes
        the five CSVs, and commits them back with the JSON this page reads.</p>
      <div class="diagram" style="position:relative">
        ${S.isNarrow() ? S.archFlow() : S.svgArch()}
        ${S.isNarrow() ? '' : `<button class="zoombtn" id="archZoomBtn">${
          S.archZoom ? '&#8854; full picture' : '&#8853; zoom to pipeline'}</button>`}
      </div>`;}},

  {id: 'citation', kicker: 'THE HARD PART · ONE INVOICE', render(){
    const ex = S.D.example;
    if (!ex?.citations) return `<h2>One invoice, checked</h2>
      <p class="lead">Not published yet (<span class="mono">docs/data/example.json</span>).</p>`;
    const text = ex.pages.map((p, i) => `=== PAGE ${i + 1} ===\n${p}`).join('\n');
    const header = ex.citations.filter(c => !c.field.startsWith('line.'));
    const failed = ex.citations.filter(c => c.field.startsWith('line.') && !c.verified);
    const clip = t => (t || '—').length > 26 ? `${t.slice(0, 25)}…` : (t || '—');
    const body = [...header, ...failed.slice(0, 8)].map(c => `<tr${c.verified ? '' : ' class="rowdup"'}>
      <td class="mono"><b>${S.esc(c.field)}</b></td>
      <td class="mono${c.verified ? ' faded' : ''}">page ${S.esc(c.page ?? '—')}
        ${c.verified ? '✓' : '✗'}</td>
      <td class="mono">${S.esc(clip(c.quote))}</td></tr>`).join('');
    const missed = ex.citations.some(c => !c.verified);
    return `<h2>One invoice, checked</h2>
      <p class="lead">${m(ex.source_file + '.pdf')} · ${ex.page_count} pages ·
        ${S.esc(ex.model)} · ${ex.extract_seconds}s. Left, the text pdfplumber reads.
        Right, what the model said and the line it says each value came from. ${missed
          ? `Highlighted rows quote something that is not on the page the model named. Those
             values are dropped, and an invoice missing a required field never lands.`
          : `Every quote here was found on the page it named. A quote that is not gets its value
             dropped, and an invoice missing a required field never lands.`}</p>
      ${two(`${S.codePanel(ex.source_file + '.pdf', 'pdfplumber, page by page', text, 'txt', 430)}
        ${verdict(['Field', 'Page · found', 'Quote the model returned'], body)}`,
        '0.85fr 1.15fr')}`;}},

  {id: 'prompt', kicker: 'THE HARD PART · THE PROMPT', render(){
    const p = S.D.prompts;
    if (!p) return `<h2>The prompt</h2>
      <p class="lead">Not published yet (<span class="mono">docs/data/prompts.json</span>).</p>`;
    return `<h2>The prompt</h2>
      <p class="lead">Read out of ${m('src/invoice_extract/extract.py')} at publish time, so this
        is the text that actually ran. ${m('{doc}')} is the page text with a page marker above
        each page. Temperature 0, a JSON schema on the response so the shape cannot vary, and a
        retry at a warmer temperature when the citation check comes back short. A second prompt
        of the same shape reads the item table; it is in the code browser as
        ${m('LINES_PROMPT')}.</p>
      ${S.codePanel('extract.py · HEADER_PROMPT',
        'the six header fields, one object, a page and a quote each', p.header_prompt, 'txt', 430)}`;}},

  {id: 'scorecard', kicker: 'THE HARD PART · THE SCORE', render(){
    const c = S.D.scorecard;
    if (!c?.fields) return `<h2>The scorecard</h2>
      <p class="lead">Not published yet (<span class="mono">docs/data/scorecard.json</span>).</p>`;
    const fields = c.fields.map(f => `<tr><td class="mono">${S.esc(f.field)}</td>
      <td>${S.meter(f.accuracy)}</td>
      <td class="num mono faded">${f.correct} / ${f.total}</td></tr>`).join('');
    const rows = c.rows.map(r => `<tr${r.status === r.expected_status ? '' : ' class="rowdup"'}>
      <td class="mono"><b>${S.esc(r.source_file)}</b></td>
      <td class="num mono faded">${r.pages}p</td>
      <td>${S.badge(r.status, r.status === 'landed' ? 'b-new' : 'b-dup')}</td>
      <td>${S.meter(r.field_accuracy)}</td>
      <td class="num mono faded">${r.citations_verified}/${r.citations}</td></tr>`).join('');
    // Name the invoice that was fully cited and still wrong, when there is one:
    // it is the whole argument for checking the totals as well as the quotes.
    const wrong = c.rows.find(r => r.citations_verified === r.citations && r.field_accuracy < 1);
    const clean = c.field_accuracy === 1 && c.citation_verified_rate === 1;
    return `<h2>The scorecard</h2>
      <p class="lead">${c.fields_correct} of ${c.fields_scored} fields correct
        (${pctv(c.field_accuracy)}), ${pctv(c.citation_verified_rate)} of them traceable to the
        page they were quoted from. ${clean
          ? `That holds while the queue is on the easy layouts. A 3B model on a CPU runner is not
             an OCR vendor, and the invoices still waiting are the ones built to break it: a page
             break through an item row, a total that does not add up, a total cell reading TBD.`
          : `A 3B model on a CPU runner is not an OCR vendor: it drops an item row and it reads a
             total off the wrong page.`}${wrong
          ? ` On ${m(wrong.source_file)} every quote checked out and a value beside one of them
            was still wrong.` : ''} A citation proves where a value came from, not that it is
        right. That is why the totals are also checked against the item rows.</p>
      ${two(`${verdict(['Field', 'Accuracy', 'Correct'], fields)}
        ${verdict(['File', 'Pages', 'Verdict', 'Field accuracy', 'Cited'], rows)}`)}`;}},

  {id: 'code', kicker: 'THE CODE', render(){
    const files = S.D.models?.files || [];
    const lines = files.reduce((a, f) => a + f.sql.split('\n').length, 0);
    return `<h2>The code</h2>
      <p class="lead">${files.length} files, ~${Math.round(lines / 10) * 10} lines.
        ${m('extract.py')} calls the model, ${m('verify.py')} decides what survives,
        ${m('publish.py')} writes the CSVs, ${m('scorecard.py')} scores them against the golden
        set. Press ▶ on an output file to see its rows from the last run.</p>
      ${S.ideHtml()}`;}},

  {id: 'result', kicker: 'THE RESULT', render(){
    const rows = S.D.tables.invoices || [];
    const s = S.D.summary || {};
    const flag = (ok, label) => ok ? '<span class="mono faded">ok</span>'
      : S.badge(label, 'b-dup');
    const body = rows.map(r => `<tr${r.is_total_consistent && r.all_fields_cited ? '' : ' class="rowdup"'}>
      <td class="mono"><b>${S.esc(r.invoice_number)}</b></td>
      <td>${S.esc(r.vendor_name)}</td>
      <td class="mono faded">${S.esc(r.invoice_date)}</td>
      <td class="mono faded">${S.esc(r.due_date ?? '—')}</td>
      <td class="num mono">${S.esc(r.currency)} ${money(r.total_amount)}</td>
      <td class="num mono faded">${r.verified_field_count} / ${r.field_count}</td>
      <td>${flag(r.is_total_consistent, 'total mismatch')}</td>
      <td>${flag(r.are_lines_complete, 'incomplete read')}</td></tr>`).join('');
    return `<h2>The result</h2>
      <p class="lead">${m('data/invoices.csv')} — ${s.invoices_landed ?? 0} invoices landed,
        ${s.invoices_quarantined ?? 0} quarantined, ${s.fields_cited ?? 0} of
        ${s.fields_extracted ?? 0} values traced to a page. Every row that still needs a human
        says so in its own columns, so nothing is paid without being seen.</p>
      ${verdict(['Invoice', 'Vendor', 'Date', 'Due', 'Total', 'Cited', 'Total check', 'Item rows'], body)}`;}},
];
