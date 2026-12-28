"""Self-contained static HTML renderer (UI_SPEC, DESIGN §9.2).

Security properties enforced here:

* One ``esc()`` choke point (``html.escape(quote=True)``) for every string that
  reaches the HTML skeleton.
* The manifest and validated annotations are embedded as JSON islands in
  ``<script type="application/json">`` blocks, with ``</`` and U+2028/2029
  escaped so nothing can break out of the script element.
* Exactly one executable ``<script>``: a static app payload that is part of
  the codebase, never derived from data. Its sha256 is pinned in the CSP
  ``script-src``. The app builds the DOM with ``textContent``/``createElement``
  only — it never assigns ``innerHTML`` from data.
* Evidence (diff content) is built from the manifest island; annotation chips
  from the annotations island, in a disjoint function (``renderOverlay`` vs
  ``renderCard``) — the information-flow enforcement of D6.

The report is fully offline: no external fonts, scripts, styles, or images.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
from typing import Optional

from . import __version__


def esc(s) -> str:
    return html.escape("" if s is None else str(s), quote=True)


def _json_island(obj) -> str:
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    # Prevent </script> breakout and JS line-separator injection.
    text = text.replace("</", "<\\/")
    text = text.replace(" ", "\\u2028").replace(" ", "\\u2029")
    return text


def _sha256_b64(s: str) -> str:
    return base64.b64encode(hashlib.sha256(s.encode("utf-8")).digest()).decode("ascii")


def target_name(repo: Optional[str]) -> str:
    """Return the target's display name, preserving product branding."""
    slug = str(repo or "").lower()
    if slug == "gobytecoin/gobyte":
        return "GoByte"
    if slug == "dashpay/dash":
        return "Dash"
    name = slug.rsplit("/", 1)[-1] or "target"
    return name[0].upper() + name[1:]


def render_html(
    manifest: dict,
    annotations: Optional[dict] = None,
    overlay_status: str = "none present",
) -> str:
    """Render a complete HTML document string.

    ``annotations`` is embedded only when validated upstream (the CLI is
    responsible for validation); ``overlay_status`` is the summary-bar label
    (``loaded (N annotations)`` / ``none present`` / ``rejected: ...`` /
    ``stale: ...``).
    """
    manifest_island = _json_island(manifest)
    overlay_present = annotations is not None
    annotations_island = _json_island(annotations) if overlay_present else "null"

    script = _APP_JS
    script_hash = _sha256_b64(script)

    src = manifest.get("source", {})
    repo = esc(src.get("repo"))
    pr = esc(src.get("pr"))
    head = esc(src.get("head_sha"))

    csp = (
        "default-src 'none'; "
        "style-src 'unsafe-inline'; "
        f"script-src 'sha256-{script_hash}'; "
        "img-src data:; base-uri 'none'; form-action 'none'"
    )

    # NOTE: everything below is a fixed skeleton; all data lives in the JSON
    # islands and is inserted into the DOM by the app via textContent only.
    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{csp}">
<title>backport-delta · {repo} · PR #{pr}</title>
<style>{_CSS}</style>
</head>
<body>
<a class="skip" href="#main">Skip to report</a>
<header>
  <div class="hdr-line">
    <strong>backport-delta</strong>
    <span id="hdr-repo"></span> ·
    <span id="hdr-pr"></span> ·
    <code id="hdr-head" tabindex="0" title="click to copy head SHA"></code>
    <span id="hdr-generated" class="muted"></span>
  </div>
  <div id="stale-banner" hidden role="alert"></div>
  <div id="run-banner" hidden role="alert"></div>
  <div id="manifest-inconsistent" hidden role="alert" class="err">
    manifest inconsistent: filter counts do not equal stored counts
  </div>
</header>
<div id="summary" class="summary" role="region" aria-label="Summary and filters"></div>
<div id="live" aria-live="polite" class="visually-hidden"></div>
<div class="layout">
  <nav id="rail" aria-label="Commits"></nav>
  <main id="main" tabindex="-1"></main>
</div>
<footer id="footer"></footer>
<div id="help" hidden role="dialog" aria-modal="true" aria-label="Keyboard help"></div>
<script type="application/json" id="bd-manifest">{manifest_island}</script>
<script type="application/json" id="bd-annotations">{annotations_island}</script>
<script>{script}</script>
</body>
</html>
"""
    # overlay_status is passed to JS via a data attribute-free channel: embed as
    # a tiny JSON island too (keeps the app's data sources uniform & escaped).
    status_island = _json_island({
        "overlay_status": overlay_status,
        "overlay_present": overlay_present,
        "target_only_label": target_name(src.get("repo")) + "-only",
    })
    doc = doc.replace(
        '<script type="application/json" id="bd-annotations">',
        f'<script type="application/json" id="bd-status">{status_island}</script>\n'
        '<script type="application/json" id="bd-annotations">',
    )
    return doc


# ---------------------------------------------------------------------------
# Static CSS (no external resources).
# ---------------------------------------------------------------------------
_CSS = """
:root{--bg:#fff;--fg:#1a1a1a;--muted:#666;--line:#ddd;--card:#fafafa;
--identical:#888;--different:#b9770e;--uponly:#7b3fb5;--dashonly:#1f6fb2;--unmapped:#c0392b;
--add:#e6ffed;--del:#ffeef0;--tok:#fff3b0;--chip:#eee;}
@media (prefers-color-scheme:dark){:root{--bg:#121212;--fg:#e8e8e8;--muted:#9aa;--line:#333;
--card:#1c1c1c;--add:#0f2a14;--del:#2a1214;--tok:#4a3f00;--chip:#2a2a2a;}}
*{box-sizing:border-box}
body{margin:0;font:14px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;color:var(--fg);background:var(--bg)}
code,pre{font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
.skip{position:absolute;left:-999px}.skip:focus{left:8px;top:8px;background:var(--bg);padding:6px;z-index:9}
.visually-hidden{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
header{padding:10px 16px;border-bottom:1px solid var(--line)}
.hdr-line{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.muted{color:var(--muted)}
.summary{display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding:8px 16px;border-bottom:1px solid var(--line)}
.chip{border:1px solid var(--line);border-radius:12px;padding:2px 10px;background:var(--chip);cursor:pointer;font-size:12px}
.chip[aria-pressed=true]{outline:2px solid var(--fg)}
.chip.identical{border-left:4px solid var(--identical)}
.chip.different{border-left:4px solid var(--different)}
.chip.upstream-only{border-left:4px solid var(--uponly)}
.chip.dash-only{border-left:4px solid var(--dashonly)}
.chip.unmapped{border-left:4px solid var(--unmapped)}
.toggle{border:1px solid var(--line);border-radius:6px;padding:2px 8px;background:var(--bg);cursor:pointer;font-size:12px}
.toggle[aria-pressed=true]{background:var(--fg);color:var(--bg)}
.layout{display:grid;grid-template-columns:260px 1fr}
nav{border-right:1px solid var(--line);padding:8px;overflow:auto}
.rail-item{display:block;width:100%;text-align:left;border:1px solid transparent;border-radius:6px;
padding:6px 8px;background:none;color:inherit;cursor:pointer}
.rail-item[aria-current=true]{border-color:var(--fg);background:var(--card)}
.badge{float:right;background:var(--chip);border-radius:8px;padding:0 6px;font-size:11px}
main{padding:12px 16px;max-width:100%}
.group{margin-bottom:28px}
.group>h2{border-bottom:2px solid var(--line);padding-bottom:4px}
.prov{font-size:12px;color:var(--muted)}
.card{border:1px solid var(--line);border-left-width:4px;border-radius:8px;background:var(--card);margin:10px 0;padding:8px}
.card.different{border-left-color:var(--different)}
.card.identical{border-left-color:var(--identical)}
.card.upstream-only{border-left-color:var(--uponly);border-left-style:dashed}
.card.dash-only{border-left-color:var(--dashonly);border-left-style:dashed}
.card-head{display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:12px}
.card:focus-within,.card:focus{outline:3px solid var(--fg);outline-offset:1px}
.cls{font-weight:bold}
.badge-approx{color:var(--different)}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:6px}
.col{border:1px solid var(--line);border-radius:6px;overflow:auto}
.col h4{margin:0;padding:2px 6px;font-size:11px;background:var(--chip)}
.hunk{margin:0;padding:4px 6px;white-space:pre;overflow-x:auto;font-size:12px}
.ln{display:block}
.ln.add{background:var(--add)}
.ln.del{background:var(--del)}
.ln.ctx{color:var(--muted)}
mark.tok{background:var(--tok);text-decoration:underline}
.empty-col{padding:10px;color:var(--muted);font-style:italic}
.annot{border:1px dashed var(--different);border-radius:6px;padding:6px;margin-top:6px;font-size:12px}
.annot .glyph{margin-right:4px}
.strip{border:1px dashed var(--line);border-radius:6px;padding:6px;margin:6px 0;color:var(--muted);cursor:pointer}
.err{background:var(--del);border:1px solid var(--unmapped);padding:8px;border-radius:6px}
.state-card{border:1px solid var(--unmapped);border-left:4px solid var(--unmapped);border-radius:8px;padding:8px;margin:10px 0}
.state-card.amber{border-color:var(--different);border-left-color:var(--different)}
details>summary{cursor:pointer}
#help{position:fixed;inset:10% 20%;background:var(--bg);border:2px solid var(--fg);border-radius:10px;padding:16px;overflow:auto;z-index:20}
@media (max-width:1199px){.layout{grid-template-columns:1fr}nav{border-right:none;border-bottom:1px solid var(--line)}}
@media (max-width:759px){.cols{grid-template-columns:1fr}}
@media (prefers-reduced-motion:reduce){*{scroll-behavior:auto!important}}
"""


# ---------------------------------------------------------------------------
# Static app JS. Builds the DOM from the JSON islands with textContent only.
# ---------------------------------------------------------------------------
_APP_JS = r"""
'use strict';
(function(){
var M = JSON.parse(document.getElementById('bd-manifest').textContent);
var statusData = JSON.parse(document.getElementById('bd-status').textContent);
var A = JSON.parse(document.getElementById('bd-annotations').textContent);

var state = {
  delta: true, raw: false, ctx: false,
  overlay: !!A,
  filters: {} // class -> true means "hidden" when active-as-exclude; we use include model
};
// filters: set of active include-classes; empty means show all.
var activeFilters = new Set();

// index annotations
var annByDiff = {}, sumByGroup = {};
if (A && A.annotations){ A.annotations.forEach(function(a){
  (annByDiff[a.difference_id]=annByDiff[a.difference_id]||[]).push(a); }); }
if (A && A.group_summaries){ A.group_summaries.forEach(function(s){
  (sumByGroup[s.group_key]=sumByGroup[s.group_key]||[]).push(s); }); }

function el(tag, cls, text){
  var e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
function copyOnClick(node, value){
  function doCopy(){ try{ navigator.clipboard && navigator.clipboard.writeText(value); }catch(e){} }
  node.addEventListener('click', doCopy);
  node.addEventListener('keydown', function(ev){ if(ev.key==='Enter'||ev.key===' '){ev.preventDefault();doCopy();} });
}
function targetName(){
  var repo = String(M.source.repo||'').toLowerCase();
  if (repo === 'gobytecoin/gobyte') return 'GoByte';
  if (repo === 'dashpay/dash') return 'Dash';
  var name = repo.split('/').pop()||'Target';
  return name.charAt(0).toUpperCase()+name.slice(1);
}
function upstreamPrLabel(){
  var g = M.groups.find(function(item){ return item.upstream_pr; });
  if (g) return g.key.split('#')[0]+'#';
  var shaGroup = M.groups.find(function(item){ return item.key.indexOf('dash:')===0; });
  return shaGroup ? 'dash#' : 'upstream#';
}
function classLabel(c){
  return c==='dash-only' ? statusData.target_only_label : c;
}

var CLASSES = ['identical','different','upstream-only','dash-only','unmapped'];
var COUNTKEY = {identical:'identical',different:'different','upstream-only':'upstream_only',
  'dash-only':'dash_only',unmapped:'unmapped'};

// -- header --
function renderHeader(){
  document.getElementById('hdr-repo').textContent = M.source.repo;
  var prn = el('span'); prn.textContent = 'PR #'+M.source.pr;
  var prc = document.getElementById('hdr-pr'); prc.textContent=''; prc.appendChild(prn);
  var h = document.getElementById('hdr-head');
  h.textContent = M.source.head_sha.slice(0,10)+'…';
  h.title = 'click to copy: '+M.source.head_sha;
  copyOnClick(h, M.source.head_sha);
  document.getElementById('hdr-generated').textContent =
    'generated '+M.run.generated_at+' · re-check: gh pr view '+M.source.pr+' --json headRefOid';
  if (M.run.state === 'error'){
    var b = document.getElementById('run-banner'); b.hidden=false; b.className='err';
    b.textContent = 'run error '+(M.run.error_code||'')+': '+(M.run.error_detail||'');
  }
}

// -- summary bar / filters --
function renderSummary(){
  var s = document.getElementById('summary'); s.textContent='';
  CLASSES.forEach(function(c,i){
    var n = M.summary.counts[COUNTKEY[c]];
    var b = el('button','chip '+c, (i+1)+' · '+n+' '+classLabel(c));
    b.setAttribute('aria-pressed','false');
    b.setAttribute('type','button');
    b.addEventListener('click', function(){ toggleFilter(c,b); });
    b.dataset.class = c;
    s.appendChild(b);
  });
  var g = el('span','muted', ' · '+M.summary.groups_total+' groups ('+M.summary.groups_ok+' ok, '+
    M.summary.groups_unmapped+' unmapped, '+M.summary.groups_upstream_unresolved+' unresolved)');
  s.appendChild(g);
  // toggles
  s.appendChild(mkToggle('delta','Delta-only (d)','delta'));
  s.appendChild(mkToggle('raw','Raw (r)','raw'));
  s.appendChild(mkToggle('ctx','Context (c)','ctx'));
  var ov = el('span','muted', ' · overlay: '+statusData.overlay_status);
  s.appendChild(ov);
  if (A){ s.appendChild(mkToggle('overlay','Annotations (a)','overlay')); }
}
function mkToggle(id,label,key){
  var b = el('button','toggle',label); b.setAttribute('type','button');
  b.setAttribute('aria-pressed', String(state[key]));
  b.addEventListener('click', function(){ state[key]=!state[key]; b.setAttribute('aria-pressed',String(state[key]));
    if(key==='overlay') announce(state.overlay?'annotations shown':'annotations hidden');
    renderMain(); });
  return b;
}
function toggleFilter(c,b){
  if (activeFilters.has(c)) activeFilters.delete(c); else activeFilters.add(c);
  b.setAttribute('aria-pressed', String(activeFilters.has(c)));
  renderMain();
}
function visibleClass(c){
  if (c==='identical' && state.delta && activeFilters.size===0) return false;
  if (activeFilters.size>0) return activeFilters.has(c);
  return true;
}

// -- commit rail --
function renderRail(){
  var nav = document.getElementById('rail'); nav.textContent='';
  M.groups.forEach(function(g,idx){
    var b = el('button','rail-item'); b.setAttribute('type','button');
    b.id = 'rail-'+idx;
    var label = el('span', null, g.key);
    b.appendChild(label);
    if (g.state==='ok'){
      var delta = (g.counts.different+g.counts.upstream_only+g.counts.dash_only);
      b.appendChild(el('span','badge', delta+' Δ'));
    } else {
      b.appendChild(el('span','badge', g.state));
    }
    b.addEventListener('click', function(){
      var t = document.getElementById('group-'+idx);
      if (t){ t.scrollIntoView(); t.focus && t.focus(); }
      setCurrent(idx);
    });
    nav.appendChild(b);
  });
}
function setCurrent(idx){
  M.groups.forEach(function(_,i){
    var r = document.getElementById('rail-'+i);
    if (r) r.setAttribute('aria-current', String(i===idx));
  });
}

// -- main --
function renderMain(){
  var main = document.getElementById('main'); main.textContent='';
  var inconsistent = false;
  M.groups.forEach(function(g,idx){ if(renderGroup(main,g,idx)) inconsistent=true; });
  document.getElementById('manifest-inconsistent').hidden = !inconsistent;
  wireRoving();
}

function renderGroup(main, g, idx){
  var sec = el('section','group'); sec.id='group-'+idx; sec.tabIndex=-1;
  var h = el('h2', null, g.key + (g.upstream_title? ' — '+g.upstream_title : ''));
  sec.appendChild(h);
  // commits
  var cl = el('div','prov');
  cl.textContent = g.commits.map(function(c){return c.role+': '+c.sha.slice(0,12)+' '+c.subject;}).join('  |  ');
  sec.appendChild(cl);

  if (g.state==='unmapped'){ renderUnmapped(sec,g); main.appendChild(sec); return false; }
  if (g.state==='upstream-unresolved'){ renderUnresolved(sec,g); main.appendChild(sec); return false; }

  // upstream provenance
  var up = el('div','prov');
  up.textContent = 'upstream: '+g.upstream.resolution_method+
    (g.upstream.merge_sha? ' @ '+g.upstream.merge_sha.slice(0,12):' (merge SHA unresolved)')+
    (g.upstream.verified? '' : '  [unverified upstream SHA]');
  sec.appendChild(up);
  var rc = document.createElement('details'); rc.appendChild(el('summary',null,'resolution command'));
  var pre = el('pre','hunk', g.upstream.resolution_command); rc.appendChild(pre); sec.appendChild(rc);

  // group summary overlay (disjoint path)
  if (state.overlay && sumByGroup[g.key]) renderGroupSummary(sec, g.key);

  // differences grouped by file pairing
  var counts = {identical:0,different:0,'upstream-only':0,'dash-only':0,unmapped:0};
  var hiddenIdentical = 0, hiddenByFilter = 0;
  (g.differences||[]).forEach(function(d){
    counts[d['class']]++;
    if (!visibleClass(d['class'])){
      if (d['class']==='identical' && state.delta && activeFilters.size===0) hiddenIdentical++;
      else hiddenByFilter++;
      return;
    }
    sec.appendChild(renderCard(d));
  });
  if (hiddenIdentical>0){
    var strip = el('div','strip', hiddenIdentical+' identical hunks hidden — show');
    strip.setAttribute('role','button'); strip.tabIndex=0;
    strip.addEventListener('click', function(){ state.delta=false; renderMain(); });
    sec.appendChild(strip);
  }
  if (hiddenByFilter>0) sec.appendChild(el('div','strip', hiddenByFilter+' hidden by filter'));

  main.appendChild(sec);
  // M1 defense-in-depth: rendered class counts must equal stored counts.
  var bad = false;
  CLASSES.forEach(function(c){ if(counts[c] !== g.counts[COUNTKEY[c]]) bad=true; });
  return bad;
}

function renderUnmapped(sec,g){
  var card = el('div','state-card');
  card.appendChild(el('strong',null,'unmapped group — every mapping candidate rejected'));
  var ul = el('ul');
  (g.mapping_evidence||[]).forEach(function(e){
    ul.appendChild(el('li',null, e.source+': '+e.value+' → '+e.outcome)); });
  card.appendChild(ul); sec.appendChild(card);
}
function renderUnresolved(sec,g){
  var card = el('div','state-card amber');
  card.appendChild(el('strong',null,'upstream merge commit unresolved (E1)'));
  card.appendChild(el('div','prov', g.upstream.resolution_command));
  if (g.upstream.candidates && g.upstream.candidates.length){
    card.appendChild(el('div','prov','candidates: '+g.upstream.candidates.join(', ')));
  } else { card.appendChild(el('div','prov','candidates: none found')); }
  sec.appendChild(card);
}
function renderGroupSummary(sec,key){
  sumByGroup[key].forEach(function(s){
    var a = el('div','annot');
    a.appendChild(el('span','glyph','🤖'));
    a.setAttribute('aria-label','AI annotation');
    a.appendChild(el('span',null,'group summary ('+A.producer.name+'): '+s.summary_md));
    if (s.suggested_upstream_prs) s.suggested_upstream_prs.forEach(function(p){
      a.appendChild(el('span','chip',' '+upstreamPrLabel()+p)); });
    sec.appendChild(a);
  });
}

// -- difference card (EVIDENCE path; overlay handled by renderOverlay) --
function renderCard(d){
  var card = el('section','card '+d['class']); card.tabIndex=0; card.dataset.card='1';
  card.setAttribute('aria-label', classLabel(d['class'])+' difference '+d.id);
  var head = el('div','card-head');
  var idc = el('code',null,d.id); idc.tabIndex=0; idc.title='click to copy difference id';
  copyOnClick(idc,d.id); head.appendChild(idc);
  head.appendChild(el('span','cls',classLabel(d['class'])));
  if (d.score) head.appendChild(el('span',null,'score '+d.score));
  if (d['class']==='identical' && d.raw_equal===false)
    head.appendChild(el('span','badge-approx','≈ normalized match'));
  if (d.ordering==='crossed') head.appendChild(el('span','badge-approx','crossed'));
  var paths = (d.upstream_path||'∅')+' | '+(d.dash_path||'∅');
  head.appendChild(el('span','muted',paths));
  if (state.raw) head.appendChild(el('span','badge','RAW'));
  // provenance disclosure
  if (d.provenance){
    var pd = document.createElement('details');
    pd.appendChild(el('summary',null,'provenance'));
    if (d.provenance.upstream_command) pd.appendChild(el('pre','hunk',d.provenance.upstream_command));
    if (d.provenance.dash_command) pd.appendChild(el('pre','hunk',d.provenance.dash_command));
    head.appendChild(pd);
  }
  card.appendChild(head);

  var cols = el('div','cols');
  cols.appendChild(renderCol('UPSTREAM', d.upstream_hunk, 'U', 'no upstream counterpart', d));
  cols.appendChild(renderCol(targetName().toUpperCase(), d.dash_hunk, 'D',
    'not in '+targetName()+' patch', d));
  card.appendChild(cols);

  // overlay chips (disjoint code path, D6)
  if (state.overlay && annByDiff[d.id]) renderOverlay(card, d.id);
  return card;
}

function pickLines(hunk, kind){
  // kind: 'removed'|'added'; choose raw vs norm per toggle (M7 fallback).
  if (state.raw) return hunk[kind+'_raw']||[];
  var n = hunk[kind+'_norm'];
  return n!=null ? n : (hunk[kind+'_raw']||[]);
}

function renderCol(label, hunk, side, emptyMsg, d){
  var col = el('div','col');
  col.appendChild(el('h4',null,label));
  if (!hunk){ col.appendChild(el('div','empty-col',emptyMsg)); return col; }
  var pre = el('pre','hunk');
  pre.appendChild(el('span','ln muted',hunk.header));
  if (state.ctx && hunk.context_before) hunk.context_before.forEach(function(l){
    pre.appendChild(lineNode(' ',l,'ctx')); });
  pickLines(hunk,'removed').forEach(function(l){ pre.appendChild(lineNode('-',l,'del')); });
  pickLines(hunk,'added').forEach(function(l){ pre.appendChild(lineNode('+',l,'add')); });
  if (state.ctx && hunk.context_after) hunk.context_after.forEach(function(l){
    pre.appendChild(lineNode(' ',l,'ctx')); });
  col.appendChild(pre);
  return col;
}
function lineNode(sign,text,cls){
  var s = el('span','ln '+cls);
  s.textContent = sign+text; // textContent: no HTML injection possible
  return s;
}

function renderOverlay(card, id){
  annByDiff[id].forEach(function(a){
    var box = el('div','annot'); box.setAttribute('aria-label','AI annotation');
    box.appendChild(el('span','glyph','🤖'));
    var line = a.judgment+' · '+a.confidence+(a.severity? ' · '+a.severity:'')+
      ' ('+A.producer.name+')';
    box.appendChild(el('span','cls',line));
    var det = document.createElement('details');
    det.appendChild(el('summary',null,'rationale'));
    det.appendChild(el('div',null,a.rationale_md)); // plain text, escaped by textContent
    box.appendChild(det);
    if (a.refs) a.refs.forEach(function(r){ box.appendChild(el('span','chip',' '+r)); });
    if (a.suggested_upstream_prs) a.suggested_upstream_prs.forEach(function(p){
      box.appendChild(el('span','chip',' '+upstreamPrLabel()+p)); });
    card.appendChild(box);
  });
}

function renderFooter(){
  var f = document.getElementById('footer');
  f.textContent = 'generator '+M.generator.version+' · matcher '+M.matcher.params_version+
    ' · token-map '+M.matcher.token_map_version+' · threshold '+M.matcher.score_threshold+
    ' · schema '+M.schema_version;
}

// -- keyboard nav --
var cards = [], focusIdx = -1;
function wireRoving(){
  cards = Array.prototype.slice.call(document.querySelectorAll('[data-card]'));
  focusIdx = -1;
}
function moveCard(delta){
  if (!cards.length) return;
  focusIdx = Math.max(0, Math.min(cards.length-1, focusIdx+delta));
  var c = cards[focusIdx]; c.focus(); c.scrollIntoView();
}
function moveGroup(delta){
  var secs = Array.prototype.slice.call(document.querySelectorAll('.group'));
  if (!secs.length) return;
  var y = window.scrollY, best=0;
  secs.forEach(function(s,i){ if (s.offsetTop<=y+5) best=i; });
  var t = Math.max(0,Math.min(secs.length-1,best+delta));
  secs[t].scrollIntoView(); setCurrent(t);
}
function announce(msg){ document.getElementById('live').textContent = msg; }

function toggleHelp(){
  var h = document.getElementById('help');
  if (h.hidden){
    h.textContent=''; h.appendChild(el('strong',null,'Keyboard'));
    var map=[['j/k','next/prev difference'],['[ ]','prev/next group'],
      ['d','delta-only'],['r','raw'],['c','context'],['a','annotations'],
      ['p','provenance'],['y','copy id'],['1-5','class filters'],['?','help'],['Esc','close']];
    var ul=el('ul'); map.forEach(function(m){ul.appendChild(el('li',null,m[0]+' — '+m[1]));});
    h.appendChild(ul); h.hidden=false;
  } else h.hidden=true;
}

document.addEventListener('keydown', function(ev){
  var t = ev.target;
  if (t && (t.tagName==='INPUT'||t.tagName==='TEXTAREA')) return;
  if (ev.key==='Escape'){ document.getElementById('help').hidden=true; return; }
  if (ev.metaKey||ev.ctrlKey||ev.altKey) return;
  switch(ev.key){
    case 'j': moveCard(1); break;
    case 'k': moveCard(-1); break;
    case '[': moveGroup(-1); break;
    case ']': moveGroup(1); break;
    case 'd': state.delta=!state.delta; renderSummary(); renderMain(); break;
    case 'r': state.raw=!state.raw; renderSummary(); renderMain(); break;
    case 'c': state.ctx=!state.ctx; renderSummary(); renderMain(); break;
    case 'a': if(A){ state.overlay=!state.overlay; renderSummary(); renderMain();
              announce(state.overlay?'annotations shown':'annotations hidden'); } break;
    case 'p': if(cards[focusIdx]){ var dt=cards[focusIdx].querySelector('details'); if(dt) dt.open=!dt.open; } break;
    case 'y': if(cards[focusIdx]){ var c=cards[focusIdx].querySelector('code'); if(c) c.click(); } break;
    case '?': toggleHelp(); break;
    default:
      if (ev.key>='1' && ev.key<='5'){
        var c = CLASSES[parseInt(ev.key,10)-1];
        var btn = document.querySelector('.chip[data-class="'+c+'"]');
        if (btn) btn.click();
      }
  }
});

renderHeader(); renderSummary(); renderRail(); renderMain(); renderFooter();
if (M.groups.length) setCurrent(0);
})();
"""
