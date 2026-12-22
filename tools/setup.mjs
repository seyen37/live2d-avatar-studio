#!/usr/bin/env node
// 取得固定版本的 LangCore Live2D Studio，拿掉它內附的角色，換上我們自己的角色包。
//
//   node tools/setup.mjs            準備 studio/（之後 cd studio && pnpm run dev）
//   node tools/setup.mjs --build    準備好之後直接建置成 studio/dist（整個資料夾可帶走，雙擊 start.bat）
//
// 角色包放在 pack/teacher04/（由 tools/build_pack.py 產生，不進 repo）。
import { execFileSync } from 'node:child_process';
import { cpSync, existsSync, mkdirSync, readdirSync, rmSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const UPSTREAM = 'https://github.com/Misakago/langcore-live2d-studio.git';
const PIN = 'e259b28'; // 2026-12-22，v2.0.0；升級時改這裡並重跑檢查
const ID = 'teacher04';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const studio = join(root, 'studio');
const pack = join(root, 'pack', ID);
const run = (cmd, args, cwd = root) =>
  execFileSync(cmd, args, { cwd, stdio: 'inherit', shell: process.platform === 'win32' });

if (!existsSync(join(pack, 'rig.json'))) {
  console.error(`找不到 ${join(pack, 'rig.json')}，請先執行 tools/build_pack.py`);
  process.exit(1);
}
if (!existsSync(studio)) run('git', ['clone', '--filter=blob:none', '--no-checkout', UPSTREAM, 'studio']);
run('git', ['checkout', '--force', PIN], studio);

// 上游角色是 CC BY-NC-ND 4.0，不能放進我們的成品。
// docs/SOURCE_ZIP.txt 是上游「下載原始碼」功能的開關，拿掉後就不會去打包已刪除的預設角色。
const packs = join(studio, 'src', 'characters');
for (const entry of readdirSync(packs, { withFileTypes: true })) {
  if (entry.isDirectory()) rmSync(join(packs, entry.name), { recursive: true });
}
for (const dir of ['public/characters', 'public/model', 'artwork', 'docs/SOURCE_ZIP.txt']) {
  rmSync(join(studio, dir), { recursive: true, force: true });
}

cpSync(pack, join(studio, 'public', 'characters', ID), { recursive: true, dereference: true });
cpSync(join(root, 'character', 'LICENSE.md'), join(studio, 'public', 'characters', ID, 'LICENSE.md'));
mkdirSync(join(packs, ID), { recursive: true });
cpSync(join(root, 'character', 'pack.json'), join(packs, ID, 'pack.json'));

run('pnpm', ['install', '--frozen-lockfile'], studio);
run('pnpm', ['run', 'check:packs'], studio);
if (process.argv.includes('--build')) {
  run('pnpm', ['run', 'build'], studio);
  cpSync(join(root, 'play'), join(studio, 'dist'), { recursive: true }); // 雙擊 start.bat 就能玩
}
console.log(`完成。試玩：cd studio && pnpm run dev，再開 http://localhost:5179/`);
