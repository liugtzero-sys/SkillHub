#!/usr/bin/env node
'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const crypto = require('crypto');
const { spawnSync } = require('child_process');
const readline = require('readline');

const SERVER_NAME = 'skillhub-mcp';
const SERVER_VERSION = '1.0.0';

const REPO = process.env.SKILLHUB_REPO || 'https://github.com/liugtzero-sys/SkillHub.git';
const BRANCH = process.env.SKILLHUB_BRANCH || 'main';
const REFRESH_MS = Math.max(10, Number(process.env.SKILLHUB_REFRESH_SECONDS || 300)) * 1000;
const TOKEN = process.env.SKILLHUB_TOKEN || '';
const MAX_FILE_BYTES = 256 * 1024;

const repoKey = crypto.createHash('sha256').update(REPO + '#' + BRANCH).digest('hex').slice(0, 12);
const CACHE_DIR = process.env.SKILLHUB_CACHE_DIR || path.join(os.tmpdir(), 'skillhub-mcp-' + repoKey);

let lastFetchAt = 0;
let staleWarn = '';

function authedUrl() {
  if (!TOKEN) return REPO;
  const m = REPO.match(/^https:\/\/(.+)$/);
  return m ? `https://x-access-token:${TOKEN}@${m[1]}` : REPO;
}

function updateRepo() {
  const gitDir = path.join(CACHE_DIR, '.git');
  if (fs.existsSync(gitDir)) {
    const f = spawnSync('git', ['-C', CACHE_DIR, 'fetch', '--depth', '1', 'origin', BRANCH], { encoding: 'utf8' });
    if (f.status !== 0) throw new Error((f.stderr || f.stdout || 'git fetch 失败').trim());
    const r = spawnSync('git', ['-C', CACHE_DIR, 'reset', '--hard', 'FETCH_HEAD'], { encoding: 'utf8' });
    if (r.status !== 0) throw new Error((r.stderr || r.stdout || 'git reset 失败').trim());
  } else {
    fs.mkdirSync(path.dirname(CACHE_DIR), { recursive: true });
    const c = spawnSync('git', ['clone', '--depth', '1', '--branch', BRANCH, '--', authedUrl(), CACHE_DIR], { encoding: 'utf8' });
    if (c.status !== 0) throw new Error((c.stderr || c.stdout || 'git clone 失败').trim());
  }
}

function refresh() {
  const now = Date.now();
  if (now - lastFetchAt < REFRESH_MS) return staleWarn;
  try {
    updateRepo();
    lastFetchAt = now;
    staleWarn = '';
  } catch (err) {
    staleWarn = '注意：最新一次从 Git 仓库拉取失败（' + String(err.message).split('\n')[0].slice(0, 160) +
      '），以下内容来自本地缓存，可能不是最新版本。';
  }
  return staleWarn;
}

function parseFrontmatter(text) {
  const m = text.match(/^---\r?\n([\s\S]*?)\r?\n---/);
  if (!m) return {};
  const out = {};
  let key = null;
  for (const raw of m[1].split(/\r?\n/)) {
    const line = raw.trimEnd();
    const km = line.match(/^([A-Za-z][A-Za-z0-9_-]*):\s*(.*)$/);
    if (km) {
      key = km[1];
      out[key] = km[2].trim();
    } else if (key && line.trim()) {
      out[key] += ' ' + line.trim();
    }
  }
  return out;
}

function findSkillDirs(root) {
  const found = [];
  (function walk(dir) {
    let entries;
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const e of entries) {
      if (!e.isDirectory() || e.name === '.git' || e.name === 'node_modules') continue;
      const sub = path.join(dir, e.name);
      if (fs.existsSync(path.join(sub, 'SKILL.md'))) found.push(sub);
      else walk(sub);
    }
  })(root);
  return found;
}

function listFiles(dir) {
  const files = [];
  (function walk(d) {
    let entries;
    try {
      entries = fs.readdirSync(d, { withFileTypes: true });
    } catch {
      return;
    }
    for (const e of entries) {
      if (e.name === '.git') continue;
      const full = path.join(d, e.name);
      if (e.isDirectory()) walk(full);
      else files.push(path.relative(dir, full));
    }
  })(dir);
  return files;
}

function resolveSkillDir(name) {
  const slug = String(name || '').trim().toLowerCase();
  const dirs = findSkillDirs(CACHE_DIR);
  for (const d of dirs) {
    if (path.basename(d).toLowerCase() === slug) return d;
  }
  for (const d of dirs) {
    let text = '';
    try {
      text = fs.readFileSync(path.join(d, 'SKILL.md'), 'utf8');
    } catch {}
    if (String(parseFrontmatter(text).name || '').toLowerCase() === slug) return d;
  }
  return null;
}

function listSkillsTool() {
  const warn = refresh();
  if (!fs.existsSync(CACHE_DIR)) {
    return { text: '技能仓库尚未拉取成功，请检查网络与 Git 可用性后重试。', isError: true };
  }
  const skills = findSkillDirs(CACHE_DIR).map((d) => {
    let text = '';
    try {
      text = fs.readFileSync(path.join(d, 'SKILL.md'), 'utf8');
    } catch {}
    const fm = parseFrontmatter(text);
    return { name: fm.name || path.basename(d), dir: path.basename(d), description: fm.description || '' };
  });
  let out = JSON.stringify({ skills }, null, 2);
  if (warn) out += '\n\n' + warn;
  return { text: out, isError: false };
}

function getSkillTool(name) {
  const warn = refresh();
  const dir = resolveSkillDir(name);
  if (!dir) {
    return {
      text: '未找到技能：' + name + '。请先用 list_skills 查看可用技能名称。' + (warn ? '\n' + warn : ''),
      isError: true,
    };
  }
  let content;
  try {
    content = fs.readFileSync(path.join(dir, 'SKILL.md'), 'utf8');
  } catch {
    return { text: '读取 SKILL.md 失败：' + name, isError: true };
  }
  const files = listFiles(dir).filter((f) => f !== 'SKILL.md');
  let out = '# 技能：' + path.basename(dir) + '\n\n' + content;
  if (files.length) {
    out += '\n\n## 技能目录内其他文件（可用 read_skill_file 读取）\n' + files.map((f) => '- ' + f).join('\n');
  }
  if (warn) out += '\n\n' + warn;
  return { text: out, isError: false };
}

function readFileTool(name, rel) {
  const warn = refresh();
  const dir = resolveSkillDir(name);
  if (!dir) {
    return {
      text: '未找到技能：' + name + '。请先用 list_skills 查看可用技能名称。' + (warn ? '\n' + warn : ''),
      isError: true,
    };
  }
  const target = path.resolve(dir, rel);
  if (target !== dir && !target.startsWith(dir + path.sep)) {
    return { text: '非法路径：不允许读取技能目录之外的文件。', isError: true };
  }
  let buf;
  try {
    buf = fs.readFileSync(target);
  } catch {
    return { text: '读取文件失败：' + rel, isError: true };
  }
  if (buf.includes(0)) return { text: '该文件为二进制内容，已跳过。', isError: true };
  let text = buf.toString('utf8');
  if (buf.length > MAX_FILE_BYTES) {
    text = text.slice(0, MAX_FILE_BYTES) + '\n\n…（文件共 ' + buf.length + ' 字节，已截断）';
  }
  return { text, isError: false };
}

const TOOLS = [
  {
    name: 'list_skills',
    description: '列出 GitHub 技能仓库中全部可用技能（名称与简介）。调用前会自动检查仓库是否有更新。',
    inputSchema: { type: 'object', properties: {}, required: [] },
  },
  {
    name: 'get_skill',
    description: '获取指定技能的完整 SKILL.md 使用说明及技能目录内的文件清单。参数 name 为 list_skills 返回的技能名。',
    inputSchema: {
      type: 'object',
      properties: { name: { type: 'string', description: '技能名称' } },
      required: ['name'],
    },
  },
  {
    name: 'read_skill_file',
    description: '读取技能目录内的参考资料或脚本文件（如 references/xxx.md）。参数 name 为技能名，file 为技能目录内的相对路径。',
    inputSchema: {
      type: 'object',
      properties: {
        name: { type: 'string', description: '技能名称' },
        file: { type: 'string', description: '技能目录内的相对路径' },
      },
      required: ['name', 'file'],
    },
  },
];

function send(msg) {
  process.stdout.write(JSON.stringify(msg) + '\n');
}

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });

rl.on('line', (line) => {
  let msg;
  try {
    msg = JSON.parse(line);
  } catch {
    return;
  }
  if (!msg || typeof msg !== 'object') return;
  if (msg.method === 'notifications/initialized' || msg.method === 'notifications/cancelled') return;
  if (msg.id === undefined || msg.id === null) return;

  const id = msg.id;
  try {
    switch (msg.method) {
      case 'initialize': {
        const protocolVersion = (msg.params && msg.params.protocolVersion) || '2024-11-05';
        send({
          jsonrpc: '2.0',
          id,
          result: {
            protocolVersion,
            capabilities: { tools: { listChanged: false } },
            serverInfo: { name: SERVER_NAME, version: SERVER_VERSION },
            instructions: '该 MCP 实时提供 GitHub 技能仓库中的技能：先用 list_skills 查看可用技能，再用 get_skill 获取技能说明，按说明执行；需要参考资料时用 read_skill_file。',
          },
        });
        break;
      }
      case 'ping':
        send({ jsonrpc: '2.0', id, result: {} });
        break;
      case 'tools/list':
        send({ jsonrpc: '2.0', id, result: { tools: TOOLS } });
        break;
      case 'tools/call': {
        const p = msg.params || {};
        const name = p.name;
        let args = p.arguments || {};
        if (typeof args === 'string') {
          try {
            args = JSON.parse(args);
          } catch {
            args = {};
          }
        }
        let result;
        if (name === 'list_skills') result = listSkillsTool();
        else if (name === 'get_skill') result = getSkillTool(args.name);
        else if (name === 'read_skill_file') result = readFileTool(args.name, args.file);
        else result = { text: '未知工具：' + name, isError: true };
        send({
          jsonrpc: '2.0',
          id,
          result: { content: [{ type: 'text', text: String(result.text) }], isError: !!result.isError },
        });
        break;
      }
      default:
        send({ jsonrpc: '2.0', id, error: { code: -32601, message: 'Method not found: ' + msg.method } });
    }
  } catch (err) {
    send({ jsonrpc: '2.0', id, error: { code: -32603, message: String((err && err.message) || err) } });
  }
});
