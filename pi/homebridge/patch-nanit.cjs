// Runs after the image restores plugins and executes the user's startup script.
const fs = require('node:fs');
const crypto = require('node:crypto');
const { execFileSync } = require('node:child_process');

const plugin = 'homebridge-nanit-pro';
const version = '1.1.17';
const original = 'ba67b276a7af64cf4ade03eaa31838aa9d81e9501018108a40c7ac8967c8ac02';
const patched = 'b3d211cec1b88960b4a7cb159ec8ba1bafcc9c14eef07031a6c4ed41a2ebd727';
const digest = data => crypto.createHash('sha256').update(data).digest('hex');

function applyPatch() {
  const requested = JSON.parse(fs.readFileSync('package.json')).dependencies?.[plugin];
  if (requested !== undefined && requested !== version) {
    throw new Error(`Review the Nanit patch for configured version ${requested}`);
  }
  const dir = `node_modules/${plugin}`;
  if (!requested || !fs.existsSync(`${dir}/package.json`)) {
    execFileSync('npm', ['install', '--save-exact', `${plugin}@${version}`], { stdio: 'inherit' });
  }
  if (JSON.parse(fs.readFileSync(`${dir}/package.json`)).version !== version) {
    throw new Error('Unexpected installed Nanit version');
  }

  const file = `${dir}/src/streamingDelegate.js`;
  const source = fs.readFileSync(file, 'utf8');
  if (digest(source) === patched) return;
  if (digest(source) !== original) throw new Error('Unrecognized Nanit streaming delegate');

  const updated = source.replace(/^( +)'-timeout', '10000000',$/gm,
    "$1'-rw_timeout', '10000000',\n$1'-analyzeduration', '1000000',\n$1'-probesize', '1000000',");
  if (digest(updated) !== patched) throw new Error('Nanit patch verification failed');
  const temporary = `${file}.${process.pid}.tmp`;
  fs.writeFileSync(temporary, updated, { mode: fs.statSync(file).mode, flag: 'wx' });
  fs.renameSync(temporary, file);
  console.log('Applied Nanit cloud stream and snapshot fixes');
}

try {
  applyPatch();
} catch (error) {
  console.warn('[Nanit startup] ' + error.message);
}
