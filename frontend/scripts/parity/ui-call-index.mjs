#!/usr/bin/env node
// The UI call index (ENH-014 PW0 FR-6, FR-7; decisions Q-A1 to Q-A4 (a), accepted 2026-11-29).
//
// Every HTTP call the MOUNTED frontend can make, computed from source with the TypeScript compiler
// API, never from what tests exercise. A call counts only when its call site is reachable from the
// entry module (src/main.tsx) through references a render or a call actually makes: a JSX use, a
// call, a property read of a store or client object, a destructured store read, an eager
// import.meta.glob. A module imported only by tests, or a component imported and never rendered,
// adds nothing. The backend guard (backend/tests/unit/test_ui_mcp_parity_guard.py) reads the
// committed file; src/test/parity/uiCallIndex.test.ts regenerates it and requires the same bytes.
//
// Network primitives: every call of the declared wrapper `api` (src/api/client.ts) and every
// direct `fetch` is resolved to a method and a server path. A template path's `${...}` parts
// normalise to `{}`; a part with a finite literal type (a union, a constant) resolves to each
// value. Anything else, and any other primitive (XMLHttpRequest, EventSource, WebSocket,
// sendBeacon, the wrapper used as a value), is listed under "unresolved", which the guard
// requires to be empty. Socket.IO emits are listed under "sockets" (the guard checks they carry
// no write).
//
// Run: `npm run parity:index` (writes frontend/parity/ui-call-index.json); `--check` exits 1 on
// drift. The output is byte-deterministic: sorted, relative paths, no timestamps.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import ts from 'typescript';

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const FRONTEND = path.resolve(HERE, '..', '..');
export const INDEX_PATH = path.join(FRONTEND, 'parity', 'ui-call-index.json');
export const ENTRY = 'src/main.tsx';
/** The declared wrapper: its body is the one place a bare fetch is not a call site. */
export const WRAPPER_FILE = 'src/api/client.ts';
const WRAPPER_NAMES = new Set(['api', 'send']);
const FORMAT = 'midataworks.ui-call-index/v1';

const TEST_FILE = /(^|\/)(test|__tests__)\/|\.(test|spec)\.[cm]?[jt]sx?$/;
const MAX_DEPTH = 6;
const MAX_PATHS = 64;

const posix = (p) => p.split(path.sep).join('/');

/** Walk a real src/ tree for .ts/.tsx files. */
function listSources(dir) {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...listSources(full));
    else if (/\.(ts|tsx)$/.test(entry.name) && !entry.name.endsWith('.d.ts')) out.push(full);
  }
  return out;
}

function compilerOptions(rootDir) {
  const tsconfig = ts.readConfigFile(path.join(FRONTEND, 'tsconfig.json'), ts.sys.readFile);
  if (tsconfig.error) throw new Error(ts.flattenDiagnosticMessageText(tsconfig.error.messageText, '\n'));
  const parsed = ts.parseJsonConfigFileContent(
    { compilerOptions: tsconfig.config.compilerOptions, files: [] },
    ts.sys,
    rootDir,
  );
  return { ...parsed.options, noEmit: true };
}

/**
 * Build the program. `files` (optional) is a virtual tree {"src/x.ts": text} rooted at `rootDir`,
 * for the generator's own fixtures; without it the real src/ under `rootDir` is read.
 */
function createProgram(rootDir, files) {
  const options = compilerOptions(rootDir);
  const host = ts.createCompilerHost(options, true);
  let rootNames;
  if (files) {
    const virtual = new Map(Object.entries(files).map(([rel, text]) => [path.join(rootDir, rel), text]));
    const { fileExists, readFile, getSourceFile, directoryExists } = host;
    host.fileExists = (f) => virtual.has(path.resolve(f)) || fileExists.call(host, f);
    host.readFile = (f) => virtual.get(path.resolve(f)) ?? readFile.call(host, f);
    host.directoryExists = (d) =>
      [...virtual.keys()].some((k) => k.startsWith(path.resolve(d) + path.sep)) || directoryExists.call(host, d);
    host.getSourceFile = (f, lang, onError, create) => {
      const text = virtual.get(path.resolve(f));
      if (text !== undefined) return ts.createSourceFile(f, text, lang, true);
      return getSourceFile.call(host, f, lang, onError, create);
    };
    rootNames = [...virtual.keys()];
  } else {
    rootNames = listSources(path.join(rootDir, 'src'));
  }
  return ts.createProgram({ rootNames, options, host });
}

function unwrap(expr) {
  let e = expr;
  while (
    e &&
    (ts.isParenthesizedExpression(e) ||
      ts.isAsExpression(e) ||
      ts.isSatisfiesExpression(e) ||
      ts.isNonNullExpression(e) ||
      ts.isTypeAssertionExpression(e))
  ) {
    e = e.expression;
  }
  return e;
}

function propName(name) {
  if (!name) return null;
  if (ts.isIdentifier(name) || ts.isStringLiteral(name) || ts.isNumericLiteral(name) || ts.isPrivateIdentifier(name)) {
    return name.text;
  }
  if (ts.isComputedPropertyName(name)) {
    const e = unwrap(name.expression);
    if (ts.isStringLiteral(e) || ts.isNoSubstitutionTemplateLiteral(e)) return e.text;
  }
  return null;
}

/** Object literals a store-style initializer returns: create<S>()((set, get) => ({ ... })). */
function returnedObjects(fn) {
  const out = [];
  const body = fn.body;
  if (!body) return out;
  if (!ts.isBlock(body)) {
    const e = unwrap(body);
    if (ts.isObjectLiteralExpression(e)) out.push(e);
    return out;
  }
  for (const st of body.statements) {
    if (ts.isReturnStatement(st) && st.expression) {
      const e = unwrap(st.expression);
      if (ts.isObjectLiteralExpression(e)) out.push(e);
    }
  }
  return out;
}

function containersOf(initializer) {
  const e = unwrap(initializer);
  if (!e) return [];
  if (ts.isObjectLiteralExpression(e)) return [e];
  const out = [];
  const visit = (x) => {
    x = unwrap(x);
    if (!x || !ts.isCallExpression(x)) return;
    visit(x.expression);
    for (const arg of x.arguments) {
      const a = unwrap(arg);
      if (ts.isArrowFunction(a) || ts.isFunctionExpression(a)) out.push(...returnedObjects(a));
      else if (ts.isCallExpression(a)) visit(a);
    }
  };
  visit(e);
  return out;
}

function globToRegExp(pattern) {
  let re = '';
  for (let i = 0; i < pattern.length; i += 1) {
    const c = pattern[i];
    if (c === '*' && pattern[i + 1] === '*') {
      re += pattern[i + 2] === '/' ? '(?:.*/)?' : '.*';
      i += pattern[i + 2] === '/' ? 2 : 1;
    } else if (c === '*') re += '[^/]*';
    else if (c === '?') re += '[^/]';
    else re += c.replace(/[.+^${}()|[\]\\]/g, '\\$&');
  }
  return new RegExp(`^${re}$`);
}

/**
 * Build the index for the frontend rooted at `rootDir` (default: this frontend). `files` is a
 * virtual tree for fixtures. Returns the index object; `serialise()` turns it into the bytes.
 */
export function buildIndex({ rootDir = FRONTEND, files } = {}) {
  const program = createProgram(rootDir, files);
  const checker = program.getTypeChecker();
  const srcRoot = path.join(rootDir, 'src') + path.sep;
  const rel = (sf) => posix(path.relative(rootDir, sf.fileName));
  const isSource = (sf) => sf.fileName.startsWith(srcRoot) && !sf.isDeclarationFile && !TEST_FILE.test(rel(sf));
  const sources = program.getSourceFiles().filter(isSource).sort((a, b) => (rel(a) < rel(b) ? -1 : 1));
  const byRel = new Map(sources.map((sf) => [rel(sf), sf]));
  const lineOf = (n) => `${rel(n.getSourceFile())}:${n.getSourceFile().getLineAndCharacterOfPosition(n.getStart()).line + 1}`;

  // ---- graph nodes -------------------------------------------------------------------------
  /** id -> {id, file, name, regions: ts.Node[], exclude: Set<ts.Node>} */
  const nodes = new Map();
  const declToNode = new Map(); // ts declaration node -> node id
  const containerOfVar = new Map(); // var node id -> {members: Map(name -> id)}
  const containers = []; // {objectLiteral, varId}
  const defaultExportOf = new Map(); // rel -> node id
  const addNode = (id, file, name, region, exclude = new Set()) => {
    nodes.set(id, { id, file, name, regions: [region], exclude });
    return id;
  };

  for (const sf of sources) {
    const file = rel(sf);
    const moduleId = addNode(`${file}:<module>`, file, '<module>', null);
    nodes.get(moduleId).regions = [];
    for (const st of sf.statements) {
      const isDefault = ts.canHaveModifiers(st) && (ts.getModifiers(st) ?? []).some((m) => m.kind === ts.SyntaxKind.DefaultKeyword);
      if (ts.isFunctionDeclaration(st) || ts.isClassDeclaration(st) || ts.isEnumDeclaration(st)) {
        const name = st.name ? st.name.text : 'default';
        const id = addNode(`${file}:${name}`, file, name, st);
        declToNode.set(st, id);
        if (isDefault) defaultExportOf.set(file, id);
      } else if (ts.isVariableStatement(st)) {
        for (const decl of st.declarationList.declarations) {
          if (!ts.isIdentifier(decl.name)) {
            nodes.get(moduleId).regions.push(decl); // a destructuring at top level runs at load
            continue;
          }
          const name = decl.name.text;
          const objects = decl.initializer ? containersOf(decl.initializer) : [];
          const exclude = new Set();
          const varId = addNode(`${file}:${name}`, file, name, decl, exclude);
          declToNode.set(decl, varId);
          const members = new Map();
          for (const obj of objects) {
            containers.push({ obj, varId });
            for (const prop of obj.properties) {
              const pname = propName(prop.name);
              if (pname === null) continue; // a spread or computed key stays with its object
              const mid = addNode(`${file}:${name}.${pname}`, file, `${name}.${pname}`, prop);
              declToNode.set(prop, mid);
              exclude.add(prop);
              members.set(pname, mid);
            }
          }
          if (objects.length) containerOfVar.set(varId, { members, direct: ts.isObjectLiteralExpression(unwrap(decl.initializer)) });
        }
      } else if (ts.isExportAssignment(st)) {
        const id = addNode(`${file}:default`, file, 'default', st);
        declToNode.set(st, id);
        defaultExportOf.set(file, id);
      } else if (
        ts.isImportDeclaration(st) ||
        ts.isInterfaceDeclaration(st) ||
        ts.isTypeAliasDeclaration(st) ||
        ts.isModuleDeclaration(st) ||
        (ts.isExportDeclaration(st) && st.moduleSpecifier)
      ) {
        // module-level imports are followed separately; types never run
      } else {
        nodes.get(moduleId).regions.push(st);
      }
    }
  }

  // Interface member -> implementation: a store's object literal is typed by its state interface,
  // so `useStore((s) => s.action)` resolves to the interface member, never to the literal.
  const implOf = new Map(); // declaration ts node -> Set(node ids)
  const addImpl = (decl, id) => {
    if (!implOf.has(decl)) implOf.set(decl, new Set());
    implOf.get(decl).add(id);
  };
  for (const { obj } of containers) {
    const ctype = checker.getContextualType(obj);
    for (const prop of obj.properties) {
      const id = declToNode.get(prop);
      if (!id) continue;
      const pname = propName(prop.name);
      const types = ctype ? (ctype.isUnionOrIntersection() ? [ctype, ...ctype.types] : [ctype]) : [];
      for (const t of types) {
        const sym = t.getProperty(pname);
        for (const d of sym?.declarations ?? []) if (d !== prop) addImpl(d, id);
      }
    }
  }

  // ---- symbol resolution -------------------------------------------------------------------
  const resolveAlias = (sym) => {
    let s = sym;
    for (let i = 0; s && s.flags & ts.SymbolFlags.Alias && i < 10; i += 1) s = checker.getAliasedSymbol(s);
    return s;
  };
  const targetsOfSymbol = (sym) => {
    const out = new Set();
    const s = resolveAlias(sym);
    for (const d of s?.declarations ?? []) {
      if (declToNode.has(d)) out.add(declToNode.get(d));
      for (const id of implOf.get(d) ?? []) out.add(id);
    }
    return out;
  };
  const wrapperDecl = (() => {
    const sf = byRel.get(WRAPPER_FILE);
    if (!sf) return { api: null, json: null };
    const find = (name) => sf.statements.find((s) => ts.isFunctionDeclaration(s) && s.name?.text === name) ??
      sf.statements.flatMap((s) => (ts.isVariableStatement(s) ? [...s.declarationList.declarations] : [])).find((d) => ts.isIdentifier(d.name) && d.name.text === name);
    return { api: find('api') ?? null, json: find('json') ?? null };
  })();
  const declOfIdentifier = (id) => {
    const s = resolveAlias(checker.getSymbolAtLocation(id));
    return s?.declarations ?? [];
  };
  const isApiRef = (id) => wrapperDecl.api && declOfIdentifier(id).includes(wrapperDecl.api);
  const isJsonRef = (id) => wrapperDecl.json && declOfIdentifier(id).includes(wrapperDecl.json);
  const isGlobal = (id, name) =>
    id.text === name && declOfIdentifier(id).some((d) => d.getSourceFile().isDeclarationFile);

  const literalValues = (type) => {
    const parts = type.isUnion() ? type.types : [type];
    const out = [];
    for (const t of parts) {
      if (t.isStringLiteral()) out.push(t.value);
      else if (t.isNumberLiteral()) out.push(String(t.value));
      else if (t.flags & ts.TypeFlags.BooleanLiteral) out.push(checker.typeToString(t));
      else return null;
    }
    return out.length ? out : null;
  };

  // ---- the reference walk ------------------------------------------------------------------
  const edges = new Map(); // id -> Map(targetId -> first site)
  const callSites = new Map(); // targetId -> [{call, from}]
  const apiCalls = []; // {call, nodeId, kind: 'api'|'fetch'}
  const odd = []; // {nodeId, site, reason}
  const sockets = []; // {nodeId, event, site}
  const globEdges = new Map(); // node id -> Set(rel)

  const addEdge = (from, to, site) => {
    if (!edges.has(from)) edges.set(from, new Map());
    const m = edges.get(from);
    if (!m.has(to)) m.set(to, site);
  };

  const containerMembers = (varId) => containerOfVar.get(varId)?.members ?? null;
  const calleeTargets = (call) => {
    const out = new Set();
    const callee = unwrap(call.expression);
    const add = (ids) => ids.forEach((x) => out.add(x));
    if (ts.isIdentifier(callee)) add(targetsOfSymbol(checker.getSymbolAtLocation(callee)));
    else if (ts.isPropertyAccessExpression(callee)) {
      add(targetsOfSymbol(checker.getSymbolAtLocation(callee.name)));
      add(memberTargets(callee.expression, [callee.name.text]));
    } else if (ts.isElementAccessExpression(callee)) {
      const keys = literalValues(checker.getTypeAtLocation(callee.argumentExpression));
      if (keys) {
        add(memberTargets(callee.expression, keys));
        const t = checker.getTypeAtLocation(callee.expression);
        for (const k of keys) add(targetsOfSymbol(t.getProperty(k)));
      }
    }
    const sig = checker.getResolvedSignature(call);
    let d = sig?.declaration;
    if (d) {
      if (declToNode.has(d)) out.add(declToNode.get(d));
      let p = d.parent;
      if (p && (ts.isPropertyAssignment(p) || ts.isVariableDeclaration(p)) && declToNode.has(p)) out.add(declToNode.get(p));
      while (p && !ts.isPropertySignature(p) && !ts.isMethodSignature(p) && !ts.isSourceFile(p) && !ts.isBlock(p)) p = p.parent;
      if (ts.isMethodSignature(d)) p = d;
      if (p && (ts.isPropertySignature(p) || ts.isMethodSignature(p))) for (const id of implOf.get(p) ?? []) out.add(id);
    }
    return out;
  };
  /** Members of a container variable named by `expr` (an identifier), by name. */
  const memberTargets = (expr, names) => {
    const e = unwrap(expr);
    if (!ts.isIdentifier(e)) return new Set();
    const out = new Set();
    for (const varId of targetsOfSymbol(checker.getSymbolAtLocation(e))) {
      const members = containerMembers(varId);
      if (!members) continue;
      for (const n of names) if (members.has(n)) out.add(members.get(n));
    }
    return out;
  };

  const inTypePosition = (n) => {
    for (let p = n.parent; p; p = p.parent) {
      if (ts.isTypeNode(p) && !ts.isExpressionWithTypeArguments(p)) return true;
      if (ts.isExpressionWithTypeArguments(p) && p.parent && ts.isHeritageClause(p.parent) && p.parent.token === ts.SyntaxKind.ImplementsKeyword) return true;
      if (ts.isStatement(p) || ts.isSourceFile(p)) return false;
    }
    return false;
  };
  const isDeclarationName = (id) => {
    const p = id.parent;
    return (
      (ts.isVariableDeclaration(p) || ts.isFunctionDeclaration(p) || ts.isClassDeclaration(p) || ts.isParameter(p) ||
        ts.isPropertyAssignment(p) || ts.isMethodDeclaration(p) || ts.isPropertyDeclaration(p) || ts.isBindingElement(p) ||
        ts.isFunctionExpression(p) || ts.isEnumMember(p) || ts.isEnumDeclaration(p) || ts.isJsxAttribute(p) ||
        ts.isPropertySignature(p) || ts.isLabeledStatement(p) || ts.isImportSpecifier(p) || ts.isImportClause(p) ||
        ts.isNamespaceImport(p) || ts.isGetAccessor(p) || ts.isSetAccessor(p)) &&
      p.name === id
    ) || (ts.isBindingElement(p) && p.propertyName === id);
  };

  const globTargets = (call, file) => {
    const arg = call.arguments[0] && unwrap(call.arguments[0]);
    const raw = [];
    if (arg && (ts.isStringLiteral(arg) || ts.isNoSubstitutionTemplateLiteral(arg))) raw.push(arg.text);
    else if (arg && ts.isArrayLiteralExpression(arg)) {
      for (const el of arg.elements) {
        const e = unwrap(el);
        if (ts.isStringLiteral(e) || ts.isNoSubstitutionTemplateLiteral(e)) raw.push(e.text);
        else return null;
      }
    } else return null;
    const dir = path.posix.dirname(file);
    const toAbs = (p) => path.posix.normalize(path.posix.join(dir, p));
    const include = raw.filter((p) => !p.startsWith('!')).map((p) => globToRegExp(toAbs(p)));
    const exclude = raw.filter((p) => p.startsWith('!')).map((p) => globToRegExp(toAbs(p.slice(1))));
    // Test files are never index sources; a glob that matches one is the 2026-11-17 bundling defect,
    // which frontend-ci.yml's bundle check and versionSlots.discovery.test.ts guard.
    return [...byRel.keys()].filter((r) => include.some((re) => re.test(r)) && !exclude.some((re) => re.test(r)));
  };

  const walkNode = (node) => {
    const visit = (n) => {
      if (node.exclude.has(n)) return;
      if (ts.isImportDeclaration(n) || ts.isInterfaceDeclaration(n) || ts.isTypeAliasDeclaration(n)) return;
      if (ts.isTypeNode(n) && !ts.isExpressionWithTypeArguments(n)) return;
      const site = () => lineOf(n);
      if (ts.isIdentifier(n) && !isDeclarationName(n) && !inTypePosition(n)) {
        const p = n.parent;
        const isPropName = (ts.isPropertyAccessExpression(p) && p.name === n) || (ts.isQualifiedName(p) && p.right === n);
        let sym = checker.getSymbolAtLocation(n);
        if (ts.isShorthandPropertyAssignment(p) && p.name === n) sym = checker.getShorthandAssignmentValueSymbol(p);
        let targets = targetsOfSymbol(sym);
        if (!isPropName) {
          for (const t of [...targets]) {
            const members = containerMembers(t);
            // A store's members are read through its state type (implOf), so calling the hook is
            // not a use of every action; a plain object (a client, a panel map) used whole is.
            if (!members || !containerOfVar.get(t).direct) continue;
            if (ts.isPropertyAccessExpression(p) && p.expression === n) {
              if (members.has(p.name.text)) targets.add(members.get(p.name.text));
            } else if (ts.isElementAccessExpression(p) && p.expression === n) {
              const keys = literalValues(checker.getTypeAtLocation(p.argumentExpression));
              for (const m of keys ? keys.filter((k) => members.has(k)).map((k) => members.get(k)) : members.values()) targets.add(m);
            } else {
              for (const m of members.values()) targets.add(m); // used whole: every member may run
            }
          }
        }
        for (const t of targets) if (t !== node.id) addEdge(node.id, t, site());
        if (wrapperDecl.api && !isPropName && isApiRef(n)) {
          const call = ts.isCallExpression(p) && unwrap(p.expression) === n ? p : null;
          if (call) apiCalls.push({ call, nodeId: node.id, kind: 'api' });
          else if (!(node.file === WRAPPER_FILE)) odd.push({ nodeId: node.id, site: site(), reason: 'the api wrapper is used as a value, not called' });
        }
        if (!isPropName && (isGlobal(n, 'fetch'))) {
          const call = ts.isCallExpression(p) && unwrap(p.expression) === n ? p : null;
          const inWrapper = node.file === WRAPPER_FILE && WRAPPER_NAMES.has(node.name);
          if (inWrapper) { /* the declared wrapper's own primitive */ } else if (call) apiCalls.push({ call, nodeId: node.id, kind: 'fetch' });
          else odd.push({ nodeId: node.id, site: site(), reason: 'fetch is used as a value, not called' });
        }
        if (!isPropName && ['XMLHttpRequest', 'EventSource', 'WebSocket'].some((g) => isGlobal(n, g))) {
          odd.push({ nodeId: node.id, site: site(), reason: `${n.text} is a network primitive the index cannot resolve` });
        }
      }
      if (ts.isPropertyAccessExpression(n)) {
        if (n.name.text === 'sendBeacon') odd.push({ nodeId: node.id, site: site(), reason: 'navigator.sendBeacon is a network primitive the index cannot resolve' });
        if (['fetch'].includes(n.name.text) && ts.isIdentifier(n.expression) && ['window', 'globalThis', 'self'].includes(n.expression.text)) {
          odd.push({ nodeId: node.id, site: site(), reason: `${n.expression.text}.fetch is not resolved; call fetch or api` });
        }
      }
      if (ts.isElementAccessExpression(n)) {
        const keys = literalValues(checker.getTypeAtLocation(n.argumentExpression));
        if (keys) {
          const t = checker.getTypeAtLocation(n.expression);
          for (const k of keys) for (const id of targetsOfSymbol(t.getProperty(k))) if (id !== node.id) addEdge(node.id, id, site());
        }
      }
      if (ts.isObjectBindingPattern(n)) {
        const t = checker.getTypeAtLocation(n);
        for (const el of n.elements) {
          const pname = propName(el.propertyName ?? el.name);
          if (pname === null || el.dotDotDotToken) continue;
          for (const id of targetsOfSymbol(t.getProperty(pname))) if (id !== node.id) addEdge(node.id, id, lineOf(el));
        }
      }
      if (ts.isCallExpression(n)) {
        const callee = unwrap(n.expression);
        if (ts.isPropertyAccessExpression(callee) && callee.name.text === 'glob' && ts.isMetaProperty(callee.expression)) {
          const matched = globTargets(n, node.file);
          if (matched === null) odd.push({ nodeId: node.id, site: site(), reason: 'import.meta.glob with a pattern that is not a literal' });
          else {
            if (!globEdges.has(node.id)) globEdges.set(node.id, new Set());
            for (const r of matched) {
              globEdges.get(node.id).add(r);
              const d = defaultExportOf.get(r);
              if (d) addEdge(node.id, d, site());
            }
          }
        }
        if (ts.isPropertyAccessExpression(callee) && callee.name.text === 'emit') {
          const ev = n.arguments[0] && unwrap(n.arguments[0]);
          sockets.push({ nodeId: node.id, event: ev && ts.isStringLiteral(ev) ? ev.text : null, site: site() });
        }
        for (const t of calleeTargets(n)) {
          if (!callSites.has(t)) callSites.set(t, []);
          callSites.get(t).push({ call: n, from: node.id });
          if (t !== node.id) addEdge(node.id, t, site());
        }
      }
      ts.forEachChild(n, visit);
    };
    // A member node's region is the whole property; a variable's is its declaration minus members.
    for (const r of node.regions) if (r) ts.forEachChild(r, visit);
  };

  for (const node of nodes.values()) walkNode(node);

  // ---- reachability ------------------------------------------------------------------------
  const moduleImports = (sf) => {
    const out = [];
    for (const st of sf.statements) {
      let spec = null;
      if (ts.isImportDeclaration(st) && !st.importClause?.isTypeOnly) spec = st.moduleSpecifier;
      else if (ts.isExportDeclaration(st) && st.moduleSpecifier && !st.isTypeOnly) spec = st.moduleSpecifier;
      if (!spec || !ts.isStringLiteral(spec)) continue;
      const resolved = ts.resolveModuleName(spec.text, sf.fileName, program.getCompilerOptions(), ts.sys).resolvedModule;
      const target = resolved && program.getSourceFile(resolved.resolvedFileName);
      if (target && isSource(target)) out.push(rel(target));
    }
    return out;
  };
  const entry = byRel.get(ENTRY);
  if (!entry) throw new Error(`the entry module ${ENTRY} is not in ${rootDir}`);
  const loaded = new Set([ENTRY]);
  const queue = [ENTRY];
  while (queue.length) {
    const r = queue.shift();
    const next = [...moduleImports(byRel.get(r))];
    for (const [id, rels] of globEdges) if (nodes.get(id).file === r) next.push(...rels); // eager globs load at import
    for (const n of next.sort()) if (!loaded.has(n)) { loaded.add(n); queue.push(n); }
  }
  const parent = new Map();
  const live = new Set();
  const roots = [...loaded].sort().map((r) => `${r}:<module>`).filter((id) => nodes.get(id).regions.length);
  const bfs = [ENTRY + ':<module>', ...roots.filter((r) => r !== ENTRY + ':<module>')];
  for (const r of bfs) { live.add(r); parent.set(r, null); }
  while (bfs.length) {
    const id = bfs.shift();
    const out = edges.get(id);
    if (!out) continue;
    for (const to of [...out.keys()].sort()) {
      if (live.has(to)) continue;
      live.add(to);
      parent.set(to, id);
      bfs.push(to);
    }
  }
  const chainOf = (id) => {
    const chain = [];
    for (let x = id; x !== null && x !== undefined; x = parent.get(x)) chain.unshift(x);
    return chain;
  };

  // ---- path, method and body resolution ---------------------------------------------------
  /** Every expression a project function returns (its own returns, not nested functions'). */
  const functionReturns = (decl) => {
    let fn = decl;
    if (ts.isVariableDeclaration(fn) && fn.initializer) fn = unwrap(fn.initializer);
    if (!(ts.isArrowFunction(fn) || ts.isFunctionDeclaration(fn) || ts.isFunctionExpression(fn)) || !fn.body) return null;
    if (!ts.isBlock(fn.body)) return [fn.body];
    const out = [];
    const visit = (n) => {
      if (ts.isFunctionLike(n)) return;
      if (ts.isReturnStatement(n)) out.push(n.expression ?? null);
      ts.forEachChild(n, visit);
    };
    ts.forEachChild(fn.body, visit);
    return out.length && !out.includes(null) ? out : null;
  };
  /** Literal strings an expression can take, or null. */
  const literals = (expr, depth = 0) => {
    const e = unwrap(expr);
    if (!e || depth > MAX_DEPTH) return null;
    if (ts.isStringLiteral(e) || ts.isNoSubstitutionTemplateLiteral(e)) return [e.text];
    if (ts.isConditionalExpression(e)) {
      const a = literals(e.whenTrue, depth + 1);
      const b = literals(e.whenFalse, depth + 1);
      return a && b ? [...a, ...b] : null;
    }
    if (ts.isTemplateExpression(e) || (ts.isBinaryExpression(e) && e.operatorToken.kind === ts.SyntaxKind.PlusToken)) {
      const parts = paths(e, depth + 1);
      return parts && parts.every((p) => !p.includes('{}')) ? parts : null;
    }
    if (ts.isIdentifier(e)) {
      for (const d of declOfIdentifier(e)) {
        if (ts.isVariableDeclaration(d) && d.initializer && ts.getCombinedNodeFlags(d) & ts.NodeFlags.Const) {
          const v = literals(d.initializer, depth + 1);
          if (v) return v;
        }
      }
    }
    return literalValues(checker.getTypeAtLocation(e));
  };
  /** One interpolated part: its literals, or a parameter hole. */
  const part = (expr, depth) => literals(expr, depth) ?? ['{}'];
  const product = (a, b) => {
    const out = [];
    for (const x of a) for (const y of b) out.push(x + y);
    return out.length > MAX_PATHS ? null : out;
  };
  /** Path strings (holes as {}) an expression builds, or null when it cannot be read. */
  const paths = (expr, depth = 0) => {
    const e = unwrap(expr);
    if (!e || depth > MAX_DEPTH) return null;
    if (ts.isStringLiteral(e) || ts.isNoSubstitutionTemplateLiteral(e)) return [e.text];
    if (ts.isTemplateExpression(e)) {
      let acc = [e.head.text];
      for (const span of e.templateSpans) {
        acc = acc && product(acc, paths(span.expression, depth + 1) ?? part(span.expression, depth + 1));
        acc = acc && product(acc, [span.literal.text]);
      }
      return acc;
    }
    if (ts.isBinaryExpression(e) && e.operatorToken.kind === ts.SyntaxKind.PlusToken) {
      const left = paths(e.left, depth + 1);
      const right = paths(e.right, depth + 1) ?? part(e.right, depth + 1);
      return left && right ? product(left, right) : null;
    }
    if (ts.isConditionalExpression(e)) {
      const a = paths(e.whenTrue, depth + 1);
      const b = paths(e.whenFalse, depth + 1);
      return a && b ? [...a, ...b] : null;
    }
    if (ts.isIdentifier(e)) {
      for (const d of declOfIdentifier(e)) {
        if (ts.isVariableDeclaration(d) && d.initializer && ts.getCombinedNodeFlags(d) & ts.NodeFlags.Const && !ts.isArrowFunction(unwrap(d.initializer))) {
          const v = paths(d.initializer, depth + 1);
          if (v) return v;
        }
      }
      return literalValues(checker.getTypeAtLocation(e));
    }
    if (ts.isCallExpression(e)) {
      const sig = checker.getResolvedSignature(e);
      let decl = sig?.declaration;
      if (decl && (ts.isArrowFunction(decl) || ts.isFunctionExpression(decl)) && ts.isVariableDeclaration(decl.parent)) decl = decl.parent;
      if (decl && isSource(decl.getSourceFile())) {
        const rets = functionReturns(decl);
        if (!rets) return null;
        const out = [];
        for (const r of rets) {
          const v = paths(r, depth + 1);
          if (!v) return null;
          out.push(...v);
        }
        return out.length > MAX_PATHS ? null : out;
      }
      return null;
    }
    return literalValues(checker.getTypeAtLocation(e));
  };
  const normalisePath = (p) => {
    const cut = p.split(/[?#]/)[0];
    return cut.startsWith('/') ? cut : null;
  };

  const paramIndex = (identifier) => {
    for (const d of declOfIdentifier(identifier)) {
      if (ts.isParameter(d) && ts.isIdentifier(d.name)) {
        const fn = d.parent;
        return { fn, index: fn.parameters.indexOf(d), decl: d };
      }
    }
    return null;
  };
  const nodeOfFunction = (fn) => {
    if (declToNode.has(fn)) return declToNode.get(fn);
    const p = fn.parent;
    if (p && (ts.isPropertyAssignment(p) || ts.isVariableDeclaration(p)) && declToNode.has(p) && unwrap(p.initializer) === fn) return declToNode.get(p);
    if (ts.isMethodDeclaration(fn) && declToNode.has(fn)) return declToNode.get(fn);
    return null;
  };
  const typeKeys = (expr) => {
    const t = checker.getTypeAtLocation(expr);
    const parts = t.isUnion() ? t.types : [t];
    const keys = new Set();
    for (const x of parts) {
      if (x.flags & (ts.TypeFlags.Any | ts.TypeFlags.Unknown)) return 'unresolved';
      if (x.flags & (ts.TypeFlags.Undefined | ts.TypeFlags.Null)) continue;
      if (!(x.flags & ts.TypeFlags.Object)) return 'unresolved';
      const props = checker.getPropertiesOfType(x);
      if (!props.length && (x.getStringIndexType() || x.getNumberIndexType())) return 'unresolved';
      for (const p of props) keys.add(p.name);
    }
    return keys;
  };
  const merge = (a, b) => (a === 'unresolved' || b === 'unresolved' ? 'unresolved' : new Set([...a, ...b]));
  /** The top-level keys a body expression sends, following parameters to every mounted caller. */
  const keysOf = (expr, depth = 0) => {
    const e = unwrap(expr);
    if (!e) return new Set();
    if (depth > MAX_DEPTH) return typeKeys(e);
    if (ts.isObjectLiteralExpression(e)) {
      let keys = new Set();
      for (const prop of e.properties) {
        if (ts.isSpreadAssignment(prop)) keys = merge(keys, keysOf(prop.expression, depth + 1));
        else {
          const n = propName(prop.name);
          if (n === null) return 'unresolved';
          keys.add(n);
        }
        if (keys === 'unresolved') return keys;
      }
      return keys;
    }
    if (ts.isConditionalExpression(e)) return merge(keysOf(e.whenTrue, depth + 1), keysOf(e.whenFalse, depth + 1));
    if (ts.isIdentifier(e)) {
      const param = paramIndex(e);
      if (param) {
        const owner = nodeOfFunction(param.fn);
        const sites = owner ? (callSites.get(owner) ?? []).filter((s) => live.has(s.from)) : [];
        if (!sites.length) return typeKeys(e);
        let keys = new Set();
        for (const s of sites) {
          const arg = s.call.arguments[param.index];
          if (!arg) continue;
          if (ts.isSpreadElement(arg)) return 'unresolved';
          keys = merge(keys, keysOf(arg, depth + 1));
          if (keys === 'unresolved') return keys;
        }
        return keys;
      }
      for (const d of declOfIdentifier(e)) {
        if (ts.isVariableDeclaration(d) && d.initializer && ts.getCombinedNodeFlags(d) & ts.NodeFlags.Const) return keysOf(d.initializer, depth + 1);
      }
    }
    return typeKeys(e);
  };
  const objectProp = (obj, name) =>
    obj.properties.find((p) => (ts.isPropertyAssignment(p) || ts.isShorthandPropertyAssignment(p)) && propName(p.name) === name);
  const propValue = (prop) => (ts.isShorthandPropertyAssignment(prop) ? prop.name : prop.initializer);

  const resolveInit = (init) => {
    // -> {methods: string[] | null, body: Set | 'unresolved' | 'multipart' | null}
    if (!init) return { methods: ['GET'], body: null };
    const e = unwrap(init);
    if (ts.isCallExpression(e) && ts.isIdentifier(unwrap(e.expression)) && isJsonRef(unwrap(e.expression))) {
      const methods = e.arguments[0] ? literals(e.arguments[0]) : null;
      return { methods, body: e.arguments[1] ? keysOf(e.arguments[1]) : null };
    }
    if (ts.isObjectLiteralExpression(e)) {
      const m = objectProp(e, 'method');
      const methods = m ? literals(propValue(m)) : ['GET'];
      const b = objectProp(e, 'body');
      let body = null;
      if (b) {
        const v = unwrap(propValue(b));
        const t = checker.getTypeAtLocation(v);
        if (t.symbol?.name === 'FormData') body = 'multipart';
        else if (ts.isCallExpression(v) && ts.isPropertyAccessExpression(v.expression) && v.expression.name.text === 'stringify') body = keysOf(v.arguments[0]);
        else body = 'unresolved';
      }
      return { methods, body };
    }
    return { methods: null, body: 'unresolved' };
  };

  const calls = [];
  const unmounted = [];
  const unresolved = odd.filter((o) => live.has(o.nodeId)).map((o) => ({ site: o.site, client: nodes.get(o.nodeId).name, reason: o.reason }));
  for (const { call, nodeId, kind } of apiCalls) {
    const node = nodes.get(nodeId);
    const site = lineOf(call);
    const rawPaths = call.arguments[0] ? paths(call.arguments[0]) : null;
    const normalised = rawPaths && rawPaths.map(normalisePath);
    const { methods, body } = resolveInit(call.arguments[1]);
    const isLive = live.has(nodeId);
    if (!normalised || normalised.includes(null) || !methods) {
      const reason = !normalised || normalised.includes(null)
        ? 'the path is not built from literals and parameters (a free string)'
        : 'the method is not a literal';
      if (isLive) unresolved.push({ site, client: node.name, reason, via: kind });
      continue;
    }
    const bodyKeys = body === null ? [] : body === 'unresolved' || body === 'multipart' ? body === 'multipart' ? 'multipart' : 'unresolved' : [...body].sort();
    const callers = [...new Set((callSites.get(nodeId) ?? []).filter((s) => live.has(s.from) && s.from !== nodeId).map((s) => lineOf(s.call)))].sort();
    for (const method of [...new Set(methods.map((m) => m.toUpperCase()))].sort()) {
      for (const p of [...new Set(normalised)].sort()) {
        if (isLive) calls.push({ method, path: p, body_keys: bodyKeys, site, client: node.name, via: kind, callers, chain: chainOf(nodeId) });
        else unmounted.push({ method, path: p, site, client: node.name });
      }
    }
  }
  const cmp = (keys) => (a, b) => {
    for (const k of keys) {
      const x = JSON.stringify(a[k]);
      const y = JSON.stringify(b[k]);
      if (x !== y) return x < y ? -1 : 1;
    }
    return 0;
  };
  calls.sort(cmp(['path', 'method', 'site']));
  unmounted.sort(cmp(['path', 'method', 'site']));
  unresolved.sort(cmp(['site', 'reason']));
  const socketList = sockets.filter((s) => live.has(s.nodeId)).map((s) => ({ event: s.event, site: s.site, client: nodes.get(s.nodeId).name }));
  socketList.sort(cmp(['event', 'site']));
  return {
    format: FORMAT,
    generator: 'frontend/scripts/parity/ui-call-index.mjs',
    entry: ENTRY,
    wrapper: `${WRAPPER_FILE} api`,
    counts: { calls: calls.length, unmounted: unmounted.length, unresolved: unresolved.length, sockets: socketList.length, modules_loaded: loaded.size },
    calls,
    unresolved,
    unmounted,
    sockets: socketList,
  };
}

export function serialise(index) {
  return `${JSON.stringify(index, null, 2)}\n`;
}

const invokedDirectly = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (invokedDirectly) {
  const bytes = serialise(buildIndex());
  if (process.argv.includes('--check')) {
    const committed = fs.existsSync(INDEX_PATH) ? fs.readFileSync(INDEX_PATH, 'utf8') : '';
    if (committed !== bytes) {
      console.error(`${posix(path.relative(process.cwd(), INDEX_PATH))} is stale: run npm run parity:index and commit it.`);
      process.exit(1);
    }
  } else {
    fs.mkdirSync(path.dirname(INDEX_PATH), { recursive: true });
    fs.writeFileSync(INDEX_PATH, bytes);
  }
}
