#!/usr/bin/env node
/**
 * Sobe um Konecty local para os roteiros de e2e da CLI: Mongo efêmero em replica set
 * (mongodb-memory-server, o mesmo dos testes do Konecty) e um processo do Konecty a partir de um
 * checkout em KONECTY_DIR (com node_modules), na porta PORT.
 *
 * Cria o admin com senha aleatória e uma conta de serviço com `metaApply` (a PAT do Job
 * `aplicar-metas`). Grava `{url, admin, metaApply}` em CREDENCIAIS (arquivo 0600) e fica no ar até
 * receber SIGTERM/SIGINT, quando desliga o Konecty e o Mongo. Nada de docker nem de `.env`.
 *
 * Uso: KONECTY_DIR=<checkout> PORT=4510 CREDENCIAIS=<arquivo> node scripts/e2e/konecty_local.mjs
 */
import { spawn } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';

const KONECTY_DIR = process.env.KONECTY_DIR;
const PORT = Number(process.env.PORT || 4510);
const CREDENCIAIS = process.env.CREDENCIAIS;
if (!KONECTY_DIR || !CREDENCIAIS) {
	console.error('defina KONECTY_DIR e CREDENCIAIS');
	process.exit(2);
}
const requireKonecty = createRequire(path.join(KONECTY_DIR, 'package.json'));
const { MongoMemoryReplSet } = requireKonecty('mongodb-memory-server');

const sleep = ms => new Promise(r => setTimeout(r, ms));
const url = `http://127.0.0.1:${PORT}`;
let replSet;
let pod;

async function desligar(codigo) {
	if (pod && pod.exitCode == null) {
		pod.kill('SIGTERM');
		await Promise.race([new Promise(r => pod.once('exit', r)), sleep(5000)]);
		if (pod.exitCode == null) pod.kill('SIGKILL');
	}
	if (replSet) await replSet.stop().catch(() => {});
	fs.rmSync(CREDENCIAIS, { force: true });
	process.exit(codigo);
}
process.on('SIGTERM', () => desligar(0));
process.on('SIGINT', () => desligar(0));

async function http(caminho, { method = 'GET', token, body } = {}) {
	const r = await fetch(`${url}${caminho}`, {
		method,
		// O login confere a origem (CSRF): a mesma do KONECTY_UI_URL.
		headers: { origin: url, ...(body && { 'content-type': 'application/json' }), ...(token && { authorization: token }) },
		body: body && JSON.stringify(body),
	});
	const text = await r.text();
	let json;
	try {
		json = JSON.parse(text);
	} catch {}
	return { status: r.status, text, json };
}

async function main() {
	replSet = await MongoMemoryReplSet.create({ replSet: { count: 1, storageEngine: 'wiredTiger' } });
	const mongoUrl = replSet.getUri('demo_6325');
	const linhas = [];
	pod = spawn(path.join(KONECTY_DIR, 'node_modules/.bin/ts-node'), ['--require', './src/instrumentation.ts', './src/server/main.ts'], {
		cwd: KONECTY_DIR,
		env: {
			PATH: process.env.PATH,
			HOME: process.env.HOME,
			TMPDIR: process.env.TMPDIR,
			TS_NODE_TRANSPILE_ONLY: 'true',
			MONGO_URL: mongoUrl,
			PORT: String(PORT),
			HOST: '127.0.0.1',
			HOSTNAME: 'konecty-local',
			LOG_LEVEL: 'warn',
			KONECTY_UI_URL: url,
			ALLOWED_ORIGINS: url,
			DISABLE_SENDMAIL: 'true',
			DISABLE_KONSISTENT: 'true',
			DISABLE_TELEMETRY: 'true',
			DISABLE_REINDEX: 'true',
		},
		stdio: ['ignore', 'pipe', 'pipe'],
	});
	const coletar = buf => linhas.push(...buf.toString().split('\n').filter(Boolean));
	pod.stdout.on('data', coletar);
	pod.stderr.on('data', coletar);
	pod.on('exit', code => {
		if (code !== 0 && code !== null) {
			console.error(`Konecty saiu com ${code}:\n${linhas.slice(-30).join('\n')}`);
		}
	});

	const limite = Date.now() + 180_000;
	while (Date.now() < limite) {
		const r = await http('/readiness').catch(() => ({ status: 0 }));
		if (r.status === 200) break;
		if (pod.exitCode != null) throw new Error('o Konecty não subiu');
		await sleep(500);
	}
	if ((await http('/readiness')).status !== 200) throw new Error('o Konecty não ficou pronto em 3 min');

	const senha = crypto.randomBytes(18).toString('base64url');
	await new Promise((resolve, reject) => {
		const s = spawn('node', ['scripts/seed-test-user.mjs'], {
			cwd: KONECTY_DIR,
			env: { ...process.env, MONGO_URL: mongoUrl, TEST_USERNAME: 'admin', TEST_PASSWORD: senha },
			stdio: 'ignore',
		});
		s.on('exit', code => (code === 0 ? resolve() : reject(new Error(`seed-test-user saiu com ${code}`))));
	});
	const login = await http('/rest/auth/login', {
		method: 'POST',
		body: { user: 'admin', password_SHA256: crypto.createHash('sha256').update(senha).digest('hex') },
	});
	const admin = login.json?.authId;
	if (!admin) throw new Error(`login do admin falhou: ${login.status}`);
	const sa = await http('/api/admin/service-accounts', {
		method: 'POST',
		token: admin,
		body: { name: 'aplicar-metas', username: 'aplicar-metas', accessMap: {}, capabilities: ['metaApply'] },
	});
	const id = sa.json?.data?._id;
	if (!id) throw new Error(`criação da conta de serviço falhou: ${sa.status}`);
	const pat = await http(`/api/admin/service-accounts/${id}/pats`, { method: 'POST', token: admin, body: { name: 'roteiro' } });
	const metaApply = pat.json?.data?.token;
	if (!metaApply) throw new Error(`PAT falhou: ${pat.status}`);

	fs.writeFileSync(CREDENCIAIS, JSON.stringify({ url, admin, metaApply }), { mode: 0o600 });
	console.log(`Konecty local pronto em ${url}`);
	await new Promise(() => {});
}

main().catch(async erro => {
	console.error(erro.message);
	await desligar(1);
});
