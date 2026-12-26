// objdiff.cjs <old ref> <new ref>: every object a test builds through a shared builder, against
// the object the same place in the same test built before. Prints equal, changed and unmatched.
const { execFileSync } = require('child_process');
const W = execFileSync('git', ['rev-parse', '--show-toplevel'], { encoding: 'utf8' }).trim();
const ts = require(W + '/frontend/node_modules/typescript');
const [oldRef, newRef, only] = process.argv.slice(2);
const git = (...a) => execFileSync('git', ['-C', W, ...a], { encoding: 'utf8', maxBuffer: 1 << 28 });
const show = (ref, p) => { try { return git('show', `${ref}:${p}`); } catch { return null; } };
const names = git('diff', '--name-only', '--diff-filter=M', `${oldRef}...${newRef}`, '--', 'frontend/src').split('\n').filter((f) => /\.test\.tsx?$/.test(f) && (!only || f.includes(only)));
const js = (src) => ts.transpileModule(src, { compilerOptions: { target: 'ES2022', module: 'CommonJS', jsx: 'react' } }).outputText;
function stub(name) {
  const f = function () { return stub(name + '()'); };
  return new Proxy(f, { get: (t, k) => k === Symbol.toPrimitive ? () => `<${name}>` : k === 'toJSON' ? () => `<${name}>` : k === Symbol.iterator ? function* () {} : k === '__stub' ? name : k === 'then' ? undefined : typeof k === 'symbol' ? undefined : stub(`${name}.${String(k)}`), ownKeys: () => ['prototype'], getOwnPropertyDescriptor: (t, k) => k === 'prototype' ? { configurable: false, enumerable: false, writable: true, value: t.prototype } : undefined });
}
const cache = new Map();
function loadModule(ref, path) {
  const key = ref + path; if (cache.has(key)) return cache.get(key);
  const src = show(ref, path); if (src === null) return null;
  const exports = {}; cache.set(key, exports);
  const req = (m) => resolve(ref, path, m) ?? stub(m);
  try { new Function('exports', 'require', js(src))(exports, req); } catch (e) { console.error('load', path, e.message); }
  return exports;
}
function resolve(ref, from, m) {
  let base = null;
  if (m.startsWith('@/')) base = 'frontend/src/' + m.slice(2);
  else if (m.startsWith('.')) base = require('path').posix.join(require('path').posix.dirname(from), m);
  if (!base || !(/test\/utils|__tests__|fixtures|constants|types/i.test(base))) return null;
  for (const x of ['.ts', '.tsx', '/index.ts']) { const r = loadModule(ref, base + x); if (r) return r; }
  return null;
}
function analyse(ref, path) {
  const src = show(ref, path); const sf = ts.createSourceFile(path, src, ts.ScriptTarget.ES2022, true, ts.ScriptKind.TSX);
  const imports = {}, decls = new Map(), shared = new Set();
  const visit = (n) => {
    if (ts.isImportDeclaration(n) && n.importClause) {
      const m = n.moduleSpecifier.text; const b = n.importClause.namedBindings;
      if (b && ts.isNamedImports(b)) for (const e of b.elements) { imports[e.name.text] = [m, (e.propertyName ?? e.name).text]; if (/^@\/test\/utils\/|test\/utils\//.test(m) && /^make[A-Z]/.test((e.propertyName ?? e.name).text)) shared.add(e.name.text); }
    }
    if (ts.isFunctionDeclaration(n) && n.name) (decls.get(n.name.text) ?? decls.set(n.name.text, []).get(n.name.text)).push(n);
    if (ts.isVariableDeclaration(n) && ts.isIdentifier(n.name) && n.initializer) (decls.get(n.name.text) ?? decls.set(n.name.text, []).get(n.name.text)).push(n);
    ts.forEachChild(n, visit);
  }; visit(sf);
  const isWrap = (n) => ts.isParenthesizedExpression(n) || ts.isAsExpression(n) || ts.isSatisfiesExpression?.(n);
  const pathOf = (n) => {
    const out = [];
    for (let c = n, p = n.parent; p; c = p, p = p.parent) {
      if (isWrap(p)) continue;
      if (ts.isCallExpression(p)) { const first = p.arguments[0]; const a = p.arguments.indexOf(c); if (first && ts.isStringLiteralLike(first) && a > 0) out.push(`"${first.text}"`); else if (a >= 0) out.push(`${p.expression.getText().replace(/\s+/g, '').slice(0, 60)}#${a}`); }
      else if (ts.isVariableDeclaration(p)) out.push('var ' + p.name.getText());
      else if (ts.isPropertyAssignment(p)) out.push('.' + p.name.getText());
      else if (ts.isArrayLiteralExpression(p)) out.push('[' + p.elements.indexOf(c) + ']');
      else if (ts.isFunctionDeclaration(p)) out.push('fn ' + p.name?.text);
      else if (ts.isBinaryExpression(p)) out.push('= ' + p.left.getText());
      else if (ts.isJsxAttribute(p)) out.push('attr ' + p.name.getText());
      else if (ts.isJsxOpeningLikeElement(p)) out.push('<' + p.tagName.getText());
      else if (ts.isBlock(p) || ts.isSourceFile(p)) { /* order is added below */ }
    }
    return out.reverse().join(' ');
  };
  const near = (list, at) => { // the declaration in the closest enclosing block
    let best = null, depth = -1;
    for (const d of list) { let b = d.parent; while (b && !ts.isBlock(b) && !ts.isSourceFile(b)) b = b.parent; let k = 0, a = at, inside = false; for (; a; a = a.parent) if (a === b) { inside = true; break; } for (let q = b; q; q = q.parent) k++; if (inside && k > depth) { best = d; depth = k; } }
    return best;
  };
  const evalNode = (node, at, stack = [], locals = {}) => {
    const scope = new Proxy({}, { has: (t, k) => typeof k === 'string' && !['undefined', 'exports', 'React'].includes(k) && !(k in globalThis && !decls.has(k) && !imports[k]), get: (t, k) => {
      if (typeof k !== 'string') return undefined;
      if (k in locals) return locals[k];
      const d = decls.has(k) ? near(decls.get(k), at) : null;
      if (d) { if (stack.includes(d)) return stub(k); return evalNode(ts.isVariableDeclaration(d) ? d.initializer : d, d, [...stack, d], locals); }
      if (imports[k]) { const m = resolve(ref, path, imports[k][0]); if (m && imports[k][1] in m) return m[imports[k][1]]; return stub(k); }
      let p = at; for (; p; p = p.parent) if (ts.isFunctionLike(p) && p.parameters.some((q) => q.name.getText().split(/\W+/).includes(k))) return /over/i.test(k) ? {} : stub('param ' + k);
      return stub(k);
    } });
    const text = js(`exports.v = (${node.getText()});`);
    const e = {}; new Function('scope', 'exports', 'React', `with (scope) { ${text.replace(/^"use strict";\s*/, '')} }`)(scope, e, stub('React')); if (e.v === undefined) throw new Error('empty value'); return e.v;
  };
  return { sf, shared, pathOf, evalNode, decls };
}
const seen = new WeakSet();
const norm = (v, d = 0) => { if (v && (typeof v === 'object' || typeof v === 'function')) { if (v.__stub) return `<${v.__stub}>`; if (typeof v === 'function') return '<fn>'; if (d > 12) return '<deep>'; if (v instanceof Date) return v.toISOString(); if (Array.isArray(v)) return v.map((x) => norm(x, d + 1)); return Object.fromEntries(Object.keys(v).sort().map((k) => [k, norm(v[k], d + 1)])); } return v === undefined ? '<undefined>' : v; };
const diff = (a, b, p = '') => { if (JSON.stringify(a) === JSON.stringify(b)) return []; if (a && b && typeof a === 'object' && typeof b === 'object' && Array.isArray(a) === Array.isArray(b)) { const out = []; for (const k of new Set([...Object.keys(a), ...Object.keys(b)])) { if (!(k in a)) out.push([`${p}${k}`, 'ABSENT', b[k]]); else if (!(k in b)) out.push([`${p}${k}`, a[k], 'ABSENT']); else out.push(...diff(a[k], b[k], `${p}${k}.`)); } return out; } return [[p.replace(/\.$/, ''), a, b]]; };
let T = [0, 0, 0];
for (const f of names) {
  let A, B; try { A = analyse(oldRef, f); B = analyse(newRef, f); } catch (e) { console.log(`${f}: ${e.message}`); continue; }
  if (!B.shared.size) continue;
  const index = (X, want) => { const m = new Map(); const v = (n) => { if (want(n)) { const p = X.pathOf(n); (m.get(p) ?? m.set(p, []).get(p)).push(n); } ts.forEachChild(n, v); }; v(X.sf); return m; };
  const news = index(B, (n) => ts.isCallExpression(n) && ts.isIdentifier(n.expression) && B.shared.has(n.expression.text));
  const olds = index(A, (n) => ts.isObjectLiteralExpression(n) || (ts.isCallExpression(n) && ts.isIdentifier(n.expression)) || (ts.isIdentifier(n) && !ts.isPropertyAccessExpression(n.parent)));
  let eq = 0; const changed = new Map(), un = [], renamed = [], extra = [];
  for (const [p, list] of news) {
    const inner = list[0]; let q = inner.parent, nested = false; for (; q; q = q.parent) if (ts.isCallExpression(q) && ts.isIdentifier(q.expression) && B.shared.has(q.expression.text)) nested = true;
    const all = olds.get(p) ?? []; const solid = all.filter((n) => !ts.isIdentifier(n)); const o = solid.length ? solid : all.filter((n) => ts.isExpression(n) && !ts.isTypeReferenceNode(n.parent) && n.parent.name !== n && !(ts.isCallExpression(n.parent) && n.parent.expression === n));
    list.forEach((n, i) => {
      const arg = n.arguments[0]; // a field written out although the builder has the same value
      if (arg && ts.isObjectLiteralExpression(arg)) for (const pr of arg.properties) { if (!ts.isPropertyAssignment(pr) && !ts.isShorthandPropertyAssignment(pr)) continue; try {
        const g = B.evalNode(n.expression, n), whole = B.evalNode(arg, arg), k = pr.name.text ?? pr.name.getText(); if (/^<param|^<rest/.test(String(norm(whole[k])))) continue; const less = { ...whole }; delete less[k];
        if (JSON.stringify(norm(g(whole))) === JSON.stringify(norm(g(less)))) extra.push(`${n.expression.text}.${k}: ${pr.getText().replace(/\s+/g, ' ').slice(0, 60)} (line ${B.sf.getLineAndCharacterOfPosition(pr.getStart()).line + 1})`); } catch {} }
      const where = p.replace(/\s+/g, ' ').slice(-110); const m = o.length === list.length ? o[i] : o.length === 1 && list.length === 1 ? o[0] : null;
      if (!m) { // a helper with a new name: the closest of the old helpers that are gone
        const nm = /(?:fn|var) (\w+)( makeW?\w+#0 .*)?$/.exec(p); const gone = [...A.decls.keys()].filter((k) => !B.decls.has(k) || (nm && k === nm[1]));
        let best = null, bestD = null, y = null; try { y = norm(B.evalNode(n, n)); } catch (e) { un.push(`${n.expression.text} at ${where}: ${e.message}`); return; }
        if (nm && !nested) for (const k of gone) { const ds = A.decls.get(k); if (ds.length !== 1) continue; let v; try { v = A.evalNode(ts.isVariableDeclaration(ds[0]) ? ds[0].initializer : ds[0], ds[0]); if (typeof v === 'function' && !v.__stub) v = v({}); v = norm(v); } catch { continue; } if (!v || typeof v !== 'object' || Array.isArray(v)) continue; const d = diff(v, y); const score = d.filter((q) => q[1] !== 'ABSENT').length - Object.keys(v).filter((q) => q in y).length; if (best === null || score < bestD.score) { best = k; bestD = { score, d, n: Object.keys(v).length }; } }
        if (best && bestD.n > 2) { renamed.push(`${nm[1]} was ${best}`); if (!bestD.d.length) eq++; for (const [k, a, b] of bestD.d) { const s = `${n.expression.text}.${k}: ${JSON.stringify(a)?.slice(0, 70)} -> ${JSON.stringify(b)?.slice(0, 70)}`; changed.set(s, (changed.get(s) ?? 0) + 1); } return; }
        un.push(`${n.expression.text} at ${where}${nested ? ' (inside another)' : ''}`); return; }
      let x, y; try { x = norm(A.evalNode(m, m)); y = norm(B.evalNode(n, n)); if (process.env.SPOIL && y && typeof y === 'object') y[Object.keys(y)[0]] = 'SPOILED'; if (typeof x !== 'object' || typeof y !== 'object') throw new Error(`not an object: ${JSON.stringify(x)} / ${JSON.stringify(y)}`); } catch (e) { un.push(`${n.expression.text} at ${where}: ${e.message}`); return; }
      const d = diff(x, y); if (!d.length) { eq++; return; }
      for (const [k, a, b] of d) { const s = `${n.expression.text}.${k}: ${JSON.stringify(a)?.slice(0, 70)} -> ${JSON.stringify(b)?.slice(0, 70)}`; changed.set(s, (changed.get(s) ?? 0) + 1); }
    });
  }
  T[0] += eq; T[1] += changed.size; T[2] += un.length;
  console.log(`\n${f.replace('frontend/src/', '')}: ${eq} equal, ${changed.size} kinds of change, ${un.length} unmatched`);
  for (const [s, c] of changed) console.log(`   x${c} ${s}`);
  for (const u of extra) console.log(`   repeats the default: ${u}`);
  for (const u of renamed) console.log(`   renamed: ${u}`);
  for (const u of un) console.log(`   ? ${u}`);
}
console.log(`\nTOTAL ${T[0]} equal, ${T[1]} kinds of change, ${T[2]} unmatched in ${names.length} files`);
