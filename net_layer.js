
// ======================= ONLINE: сетевой слой (Rubezh Online) =======================
// Подключается к Python-серверу (FastAPI + WebSockets), получает карту и снапшоты,
// делает предсказание движения локального игрока и интерполяцию остальных.
var NET = {
	ws: null,
	state: "off", // off | connecting | online | lost
	base: "",
	youId: 0,
	roomInfo: null,
	seq: 0,
	hist: [],
	rtt: 0,
	lastPingSent: 0,
	snapRate: 15,
	lastSnapAt: 0,
	lostReason: null,
	reconnectTries: 0,
	roster: new Map(),
	bulletMap: new Map()
};
window.__rubezhNet = NET;
NET.init = function() {
	if (NET.base) return NET.base;
	try {
		const saved = localStorage.getItem("rubezh_server_base");
		if (saved) { NET.base = saved; return NET.base; }
	} catch {}
	if (location.protocol === "http:" || location.protocol === "https:") NET.base = location.origin;
	return NET.base;
};
NET.wsUrl = function(roomId, name) {
	const b = NET.init();
	const proto = b.startsWith("https") ? "wss://" : "ws://";
	const host = b.replace(/^https?:\/\//, "").replace(/\/+$/, "");
	return proto + host + "/ws?room=" + encodeURIComponent(roomId) + "&name=" + encodeURIComponent(name);
};
NET.send = function(obj) {
	if (NET.ws && NET.ws.readyState === 1) {
		try { NET.ws.send(JSON.stringify(obj)); } catch {}
	}
};
NET.act = function(a, extra) {
	const msg = Object.assign({ t: "act", a }, extra || {});
	NET.send(msg);
};
NET.close = function() {
	NET.closing = true; // намеренное закрытие — onclose не должен считать это обрывом
	if (NET.ws) { try { NET.ws.close(); } catch {} }
	NET.ws = null;
	NET.state = "off";
	NET.hist = [];
	NET.seq = 0;
};
NET.connect = function(engine, roomId, name) {
	NET.close();
	NET.closing = false;
	NET.state = "connecting";
	NET.lostReason = null;
	NET.bulletMap = new Map();
	NET.roster = new Map();
	let ws;
	const url = NET.wsUrl(roomId, name);
	try { ws = new WebSocket(url); } catch (e) {
		engine.netConnectFail("Не удалось открыть соединение");
		return;
	}
	NET.ws = ws;
	ws.onopen = () => {};
	ws.onmessage = (ev) => {
		let msg;
		try { msg = JSON.parse(ev.data); } catch { return; }
		try { engine.netHandleMessage(msg); } catch (err) { console.error("net msg error", err); }
	};
	ws.onerror = () => {};
	ws.onclose = () => {
		if (NET.state === "off" || NET.closing) return;
		const wasOnline = NET.state === "online";
		NET.state = "lost";
		NET.lostReason = wasOnline ? "Соединение с сервером потеряно" : "Сервер недоступен";
		engine.netConnectionLost(wasOnline);
	};
};
// ---------------------------------------------------------------- сервер-браузер
NET.fetchServers = async function() {
	const b = NET.init();
	if (!b) throw new Error("no-server");
	const res = await fetch(b.replace(/\/+$/, "") + "/api/servers", { cache: "no-store" });
	if (!res.ok) throw new Error("http-" + res.status);
	const data = await res.json();
	return data.servers || [];
};

// ======================= GameEngine: онлайн-методы =======================
GameEngine.prototype.netStartOnline = function(roomId, name) {
	if (name !== undefined && name !== null) this.setPlayerName(name);
	NET.init();
	if (!NET.base) {
		this.phase = "title";
		document.body.dataset.state = "title";
		this.engineError = "Онлайн недоступен: откройте игру с сервера или укажите адрес сервера";
		this.engineErrorUntil = performance.now() + 6000;
		this.netActive = false;
		this.emitHud();
		return;
	}
	this.sound.unlock();
	this.keys.clear();
	this.mouseDown = false;
	this.mouseJustPressed = false;
	this.mapExpanded = false;
	this.netActive = true;
	this.netWorldReady = false;
	this.netRoomId = roomId;
	this.netMatchOver = false;
	this.phase = "playing";
	document.body.dataset.state = "playing";
	this.sound.setMusicState("battle");
	this.killBanner = "Подключение к серверу…";
	this.killBannerTimer = 3;
	this.netConnectFailTimer && clearTimeout(this.netConnectFailTimer);
	this.netConnectFailTimer = setTimeout(() => {
		if (NET.state !== "online" && this.netActive) {
			this.netConnectFail("Сервер не ответил (таймаут)");
		}
	}, 12000);
	this.netLastRoom = roomId;
	NET.connect(this, roomId, this.playerName);
	this.emitHud();
};
GameEngine.prototype.netConnectFail = function(reason) {
	this.netActive = false;
	this.netLastRoom = null;
	this.netWorldReady = false;
	NET.close();
	this.phase = "title";
	document.body.dataset.state = "title";
	this.sound.setMusicState("menu");
	this.engineError = reason;
	this.engineErrorUntil = performance.now() + 6000;
	this.killBanner = null;
	this.initWorld(true);
	this.emitHud();
};
GameEngine.prototype.netConnectionLost = function(wasOnline) {
	if (!this.netActive) return;
	// слабое соединение: показываем баннер, пробуем переподключиться
	this.engineError = NET.lostReason + " — переподключение…";
	this.engineErrorUntil = performance.now() + 4000;
	if (this.reconnectT === undefined) this.reconnectT = 0;
	this.reconnectT++;
	if (this.reconnectT > 8) {
		this.netConnectFail("Не удалось переподключиться");
		return;
	}
	const delay = Math.min(5000, 700 * this.reconnectT);
	this.netReconnectTimer && clearTimeout(this.netReconnectTimer);
	this.netReconnectTimer = setTimeout(() => {
		if (!this.netActive) return;
		NET.state = "connecting";
		NET.connect(this, this.netRoomId, this.playerName);
	}, delay);
};
GameEngine.prototype.netCleanup = function() {
	this.netLastRoom = null;
	if (!this.netActive && !NET.ws) return;
	this.netActive = false;
	this.netWorldReady = false;
	this.netReconnectTimer && clearTimeout(this.netReconnectTimer);
	this.netConnectFailTimer && clearTimeout(this.netConnectFailTimer);
	this.reconnectT = 0;
	NET.close();
	this.netActorMap = null;
	this.netBullets = null;
};
// ---------------------------------------------------------------- мир из welcome
GameEngine.prototype.netInitWorld = function(msg) {
	const m = msg.map;
	this.worldSize = m.worldSize;
	this.mapKm = m.mapKm;
	this.mapName = m.name || null;
	this.mapTheme = m.theme || null;
	this.riverPoints = (m.river || []).map((p) => ({ x: p[0], y: p[1] }));
	this.riverHalfWidth = m.rhw || 0;
	this.bridges = m.bridges || [];
	this.roads = m.roads || [];
	this.buildings = (m.buildings || []).map((b) => ({
		id: b[0], kind: b[1], x: b[2], y: b[3], w: b[4], h: b[5],
		floorColor: b[6], roofColor: b[7], roofTrim: b[8], roofAlpha: 1
	}));
	this.obstacles = (m.obstacles || []).map((o) => ({
		id: o[0], kind: o[1], x: o[2], y: o[3], radius: o[4], w: o[5], h: o[6],
		angle: o[7], hp: o[8], maxHp: o[9], solid: !!o[10], destructible: !!o[11],
		hitFlash: 0, scale: o[12], variant: o[13],
		buildingId: o[14] || undefined,
		wallColor: o[15] || undefined, wallEdge: o[16] || undefined, wallLight: o[17] || undefined
	}));
	this.rebuildObsGrid();
	this.buildings.forEach((b) => { b.roofAlpha = 1; });
	this.bombSites = m.bombSites || [];
	this.spawnsBlue = m.spawnsBlue || [];
	this.spawnsRed = m.spawnsRed || [];
	this.mapZones = m.mapZones || [];
	this.mapLabels = m.mapLabels || [];
	this.loot = (m.loot || []).map((l) => ({
		id: l[0], itemId: l[1], x: l[2], y: l[3], vx: 0, vy: 0, count: l[4],
		bobPhase: Math.random() * Math.PI * 2
	}));
	this.bullets = [];
	this.grenades = [];
	this.smokeClouds = [];
	this.fireZones = [];
	this.airdrops = [];
	this.damageNumbers = [];
	this.soundBlips = [];
	this.decals = [];
	this.rings = [];
	this.killFeed = [];
	this.matchStats = createEmptyMatchStats();
	this.matchTime = 0;
	this.trauma = 0;
	this.hitstop = 0;
	this.hitmarkerTimer = 0;
	this.damageVignette = 0;
	this.endDelay = 0;
	this.pendingOutcome = null;
	this.winnerTeam = null;
	this.killerName = null;
	this.killerWeapon = null;
	this.killBanner = null;
	this.killBannerTimer = 0;
	this.matchXpAwarded = false;
	this.lastMatchXp = 0;
	this.lastMatchKillXp = 0;
	this.lastMatchWinXp = 0;
	this.finalRank = 1;
	this.timeScale = 1;
	this.scopeZoomIdx = 2;
	this.stepAccum.clear();
	for (const pt of this.particles) pt.active = false;
	// актёры
	this.actors = [];
	this.playerRef = void 0;
	this.netActorMap = new Map();
	this.netBullets = NET.bulletMap;
	const room = msg.room || {};
	this.mode = room.mode || "br";
	this.serverId = room.isFun ? "fun-online" : "online";
	this.squadSize = room.targetSquad || 1;
	this.tdmTargetKills = (room.info && room.info.targetKills) || 25;
	this.teamScoreBlue = 0;
	this.teamScoreRed = 0;
	this.roundNumber = 1;
	this.roundWinsBlue = 0;
	this.roundWinsRed = 0;
	this.roundTargetWins = 3;
	this.roundTimeLeft = 0;
	this.roundResetTimer = 0;
	this.bomb = {
		status: "carried", carrierId: null, x: 0, y: 0, siteId: null, timer: 30,
		maxTimer: 30, actionProgress: 0, actionKind: null, actorActionId: null
	};
	if (this.mode !== "br") this.storm = {
		phase: 0, cx: this.worldSize / 2, cy: this.worldSize / 2, radius: this.worldSize * 5,
		nextCx: this.worldSize / 2, nextCy: this.worldSize / 2, nextRadius: this.worldSize * 5,
		startCx: this.worldSize / 2, startCy: this.worldSize / 2, startRadius: this.worldSize * 5,
		timer: 1e9, duration: 1e9, shrinking: false, dps: 0
	};
	else this.storm = {
		phase: 0, cx: this.worldSize / 2, cy: this.worldSize / 2, radius: this.worldSize * .72,
		nextCx: this.worldSize / 2, nextCy: this.worldSize / 2, nextRadius: STORM_PHASES[0].radius,
		startCx: this.worldSize / 2, startCy: this.worldSize / 2, startRadius: this.worldSize * .72,
		timer: STORM_PHASES[0].wait, duration: STORM_PHASES[0].wait, shrinking: false,
		dps: STORM_PHASES[0].dps
	};
	// ростер
	NET.roster = new Map();
	for (const r of (msg.ro || [])) NET.roster.set(r[0], { id: r[0], name: r[1], team: r[2], bot: !!r[3], color: r[4] });
	// локальный игрок
	const me = NET.roster.get(NET.youId) || { name: this.playerName, team: "", bot: false, color: "#f0be86" };
	const p = this.createActor(NET.youId, me.name, this.worldSize / 2, this.worldSize / 2, true, "#f0be86");
	p.color = this.customization.bodyColor;
	p.handColor = this.customization.handColor;
	p.accentColor = this.customization.accentColor;
	p.knifeId = this.customization.knifeId;
	p.weaponSkinId = this.customization.weaponSkinId;
	p.team = me.team || null;
	p.netErrX = 0;
	p.netErrY = 0;
	this.actors.push(p);
	this.netActorMap.set(NET.youId, p);
	this.playerRef = p;
	this.camX = p.x;
	this.camY = p.y;
	this.camZoom = .85;
	this.netWorldReady = true;
};
// ---------------------------------------------------------------- обработка сообщений
GameEngine.prototype.netHandleMessage = function(msg) {
	if (!this.netActive && NET.state !== "connecting") return;
	switch (msg.t) {
		case "welcome": {
			NET.youId = msg.you;
			NET.roomInfo = msg.room || {};
			if (msg.snap) NET.snapRate = msg.snap;
			this.netInitWorld(msg);
			NET.state = "online";
			this.reconnectT = 0;
			this.killBanner = null;
			this.engineError = null;
			this.emitHud();
			break;
		}
		case "map": {
			if (this.netWorldReady) {
				// матч перезапущен — новый мир
				this.netInitWorld({ map: msg.map, room: NET.roomInfo, ro: [], you: NET.youId });
				this.netMatchOver = false;
				this.phase = "playing";
				document.body.dataset.state = "playing";
				this.sound.setMusicState("battle");
				this.emitHud();
			}
			break;
		}
		case "snap": {
			if (!this.netWorldReady) return;
			this.netApplySnap(msg);
			NET.lastSnapAt = performance.now();
			break;
		}
		case "ev": {
			if (this.netWorldReady) this.netHandleEvent(msg.ev);
			break;
		}
		case "pong": {
			if (msg.ts) NET.rtt = Math.round(performance.now() - msg.ts);
			break;
		}
		case "kick": {
			this.netConnectFail(msg.reason || "Отключено сервером");
			break;
		}
	}
};
// ---------------------------------------------------------------- применение снапшота
GameEngine.prototype.netApplySnap = function(snap) {
	const p = this.getPlayer();
	const roster = NET.roster;
	if (snap.ro) for (const r of snap.ro) roster.set(r[0], { id: r[0], name: r[1], team: r[2], bot: !!r[3], color: r[4] });
	const seen = new Set();
	for (const row of snap.p) {
		const id = row[0];
		seen.add(id);
		let a = this.netActorMap.get(id);
		if (!a) {
			const info = roster.get(id) || { name: "Боец", team: "", bot: true, color: BOT_COLORS[0] };
			a = this.createActor(id, info.name, row[1], row[2], id === NET.youId, info.color || "#c8c4bc");
			if (id === NET.youId) {
				a.color = this.customization.bodyColor;
				a.handColor = this.customization.handColor;
				a.accentColor = this.customization.accentColor;
				a.knifeId = this.customization.knifeId;
				a.weaponSkinId = this.customization.weaponSkinId;
			}
			a.handColor = a.handColor || a.color;
			a.netErrX = 0;
			a.netErrY = 0;
			this.actors.push(a);
			this.netActorMap.set(id, a);
			this.playerRef = void 0;
		}
		const alive = !!row[5];
		if (a === p) {
			// --- локальный игрок: состояние из "you"
			const you = snap.you || {};
			this.netApplyYou(p, you);
			// предсказание-реконсиляция
			const ack = snap.as || 0;
			NET.hist = NET.hist.filter((h) => h.seq > ack);
			let rx = you.x, ry = you.y, rvx = p.vx, rvy = p.vy;
			for (const h of NET.hist) {
				const step = this.netReplayStep(rvx, rvy, rx, ry, h, h.dt);
				rvx = step.vx; rvy = step.vy; rx = step.x; ry = step.y;
			}
			if (typeof rx === "number") {
				const ex = rx - p.x, ey = ry - p.y;
				if (Math.hypot(ex, ey) > 300) {
					p.x = rx; p.y = ry; p.netErrX = 0; p.netErrY = 0;
				} else {
					p.netErrX = ex * .85;
					p.netErrY = ey * .85;
				}
			}
		} else {
			// --- удалённый актёр
			a.netTx = row[1];
			a.netTy = row[2];
			a.netTa = row[3];
			a.hp = row[4];
			a.alive = alive;
			a.activeSlot = row[6];
			const wid = row[7];
			if (!a.slots[a.activeSlot] || a.slots[a.activeSlot].weaponId !== wid) {
				a.slots = [null, null, { weaponId: "fists", ammoInMag: 0 }, null];
				if (wid !== "fists" || a.activeSlot !== 2) a.slots[a.activeSlot] = { weaponId: wid, ammoInMag: 0 };
			}
			a.vest = row[8];
			a.helmet = row[9];
			a.meleeSwing = row[10];
			if (row[11] > a.muzzleFlash) a.muzzleFlash = row[11];
			a.team = row[13] || null;
			a.boost = row[14] || 0;
			const healKind = row[15];
			a.activeHeal = healKind ? { kind: healKind, timer: 0, duration: 2 } : null;
			a.reloadTimer = row[16] || 0;
			a.reloadDuration = row[17] || 0;
			a.walkDist = row[18];
			a.inBush = !!row[19];
			a.hasBomb = !!row[20];
			if (!alive && a.alive !== false) {
				// умер между снапшотами (если не было события kill)
			}
			if (alive) a.deathTimer = 0;
		}
	}
	// убрать пропавших
	for (let i = this.actors.length - 1; i >= 0; i--) {
		const a = this.actors[i];
		if (a !== p && !seen.has(a.id)) {
			this.netActorMap.delete(a.id);
			this.actors.splice(i, 1);
			this.playerRef = void 0;
		}
	}
	// пули
	const liveBullets = new Set();
	for (const row of snap.b) {
		const id = row[0];
		liveBullets.add(id);
		let b = this.netBullets.get(id);
		const wDef = WEAPONS[row[7]] || WEAPONS.m9;
		if (!b) {
			b = {
				id, ownerId: row[8], ownerName: "",
				x: row[1], y: row[2], prevX: row[3], prevY: row[4],
				vx: row[5], vy: row[6],
				damage: 0, dist: 0, maxRange: 1e9,
				width: wDef.tracerWidth, tracerLen: wDef.tracerLength,
				color: wDef.soundType === "sniper" ? (row[7] === "awm" ? "#e6f7ff" : "#fff7c2") : isShotgunWeapon(row[7]) ? "#ffb74d" : wDef.ammoType === "556" ? "#d9ffbf" : "#ffe896",
				ricochetsLeft: 0, falloffStart: 0, knockback: 0, armorPierce: 0
			};
			this.netBullets.set(id, b);
			this.bullets.push(b);
		} else {
			b.x = row[1]; b.y = row[2]; b.vx = row[5]; b.vy = row[6];
		}
	}
	for (const [id, b] of this.netBullets) {
		if (!liveBullets.has(id)) {
			this.netBullets.delete(id);
			const idx = this.bullets.indexOf(b);
			if (idx >= 0) this.bullets.splice(idx, 1);
		}
	}
	// гранаты
	this.grenades = snap.g.map((row) => ({
		id: row[0], kind: row[1], x: row[2], y: row[3], z: row[4], vz: 0,
		vx: 0, vy: 0, fuse: 1, maxFuse: 1, angle: row[5], ownerId: -1, ownerName: ""
	}));
	// дым/огонь/аирдропы
	this.smokeClouds = snap.sm.map((row) => ({
		x: row[0], y: row[1], r: row[2], maxR: row[3], life: row[4], maxLife: row[5]
	}));
	this.fireZones = snap.fz.map((row) => ({
		x: row[0], y: row[1], r: row[2], maxR: row[2], life: row[3], maxLife: 7.5, tick: 1, ownerId: null
	}));
	for (const f of this.fireZones) {
		if (!this.netFireSound || this.netFireSound.x !== f.x) {
			const sp = this.spatialToPlayer(f.x, f.y);
			if (sp.distance < 1400) { this.sound.playFire(sp.distance, sp.pan); this.netFireSound = f; }
		}
	}
	this.airdrops = snap.ad.map((row) => ({
		x: row[0], y: row[1], altitude: row[2], landed: !!row[3], opened: false, pulse: 0
	}));
	// зона
	if (snap.storm && this.mode === "br") {
		const s = snap.storm;
		this.netStorm = { cx: s[0], cy: s[1], radius: s[2], phase: s[3], timer: s[4], shrinking: !!s[5], dps: s[6] };
	}
	// бомба/счёт
	if (snap.bomb) {
		const b = snap.bomb;
		this.bomb.status = b[0];
		this.bomb.x = b[1];
		this.bomb.y = b[2];
		this.bomb.siteId = b[3] || null;
		this.bomb.timer = b[4];
		this.bomb.actionProgress = b[5];
		this.bomb.actionKind = b[6] || null;
		this.bomb.actorActionId = b[7] || null;
	}
	const sc = snap.sc || {};
	this.teamScoreBlue = sc.tb ?? this.teamScoreBlue;
	this.teamScoreRed = sc.tr ?? this.teamScoreRed;
	this.tdmTargetKills = sc.target ?? this.tdmTargetKills;
	this.tdmTimeLimit = 240;
	this.roundNumber = sc.rNum ?? this.roundNumber;
	this.roundWinsBlue = sc.wb ?? this.roundWinsBlue;
	this.roundWinsRed = sc.wr ?? this.roundWinsRed;
	this.roundTargetWins = sc.rTarget ?? this.roundTargetWins;
	this.roundTimeLeft = sc.rTime ?? this.roundTimeLeft;
	this.roundResetTimer = 0;
	// события
	for (const ev of snap.ev) this.netHandleEvent(ev);
};
GameEngine.prototype.netApplyYou = function(p, you) {
	p.hp = you.hp;
	p.boost = you.boost;
	p.stamina = you.stam;
	p.alive = !!you.alive;
	p.vest = you.vest;
	p.helmet = you.helmet;
	p.pack = you.pack;
	p.scope = you.scope;
	p.kills = you.kills;
	p.damageDealt = you.dmg || 0;
	p.team = you.team || null;
	p.hasBomb = !!you.hasBomb;
	p.respawnTimer = you.resawn || 0;
	p.ammo = { "9mm": you.ammo["9mm"] ?? 0, "556": you.ammo["556"] ?? 0, "762": you.ammo["762"] ?? 0, "12ga": you.ammo["12ga"] ?? 0 };
	p.meds = {
		bandage: you.meds.bandage ?? 0, medkit: you.meds.medkit ?? 0, soda: you.meds.soda ?? 0,
		painkiller: you.meds.painkiller ?? 0, frag: you.meds.frag ?? 0, smoke: you.meds.smoke ?? 0,
		molotov: you.meds.molotov ?? 0
	};
	p.slots = (you.slots || []).map((sl) => sl ? { weaponId: sl.wid, ammoInMag: sl.mag } : null);
	if (you.slot !== undefined && p.slots[you.slot]) p.activeSlot = you.slot;
	p.reloadTimer = you.reload || 0;
	p.reloadDuration = you.reloadDur || 0;
	if (you.heal) {
		if (!p.activeHeal || p.activeHeal.kind !== you.heal) p.activeHeal = { kind: you.heal, timer: (you.healP || 0) * 2.4, duration: 2.4 };
		else p.activeHeal.timer = (you.healP || 0) * p.activeHeal.duration;
	} else p.activeHeal = null;
	p.dashCooldown = you.dashCd || 0;
	p.dashTimer = you.dashT || 0;
	p.dashVx = you.dashVx || 0;
	p.dashVy = you.dashVy || 0;
};
// ---------------------------------------------------------------- события сервера
GameEngine.prototype.netHandleEvent = function(ev) {
	const e = ev.e;
	if (e === "shot") {
		const isYou = ev.sid === NET.youId;
		const wDef = WEAPONS[ev.wid];
		const st = wDef ? wDef.soundType : "pistol";
		if (isYou) this.sound.playShot(st, 0, 0);
		else {
			const sp = this.spatialToPlayer(ev.x, ev.y);
			if (sp.distance < 1400) this.sound.playShot(st, sp.distance, sp.pan);
		}
		this.soundBlips.push({ x: ev.x, y: ev.y, life: .7, maxLife: .7, kind: "shot" });
	} else if (e === "hit") {
		const sp = this.spatialToPlayer(ev.x, ev.y);
		const armorTier = ev.armor;
		if (armorTier > 0) {
			this.spawnBurst(ev.x, ev.y, "#ffd166", 4, 175, 2.8);
			this.spawnBurst(ev.x, ev.y, "#c92a2a", 3, 130);
			this.sound.playArmorHit(sp.distance, armorTier, false, sp.pan);
		} else {
			this.spawnBurst(ev.x, ev.y, "#c92a2a", 5, 160);
			this.sound.playHit(sp.distance, "flesh", sp.pan);
		}
		if (ev.sid === NET.youId) {
			this.matchStats.hit += 1;
			this.hitmarkerTimer = .16;
			this.hitmarkerKill = !!ev.lethal;
		}
		if (ev.lethal) this.spawnBurst(ev.x, ev.y, "#c92a2a", 10, 210, 4.5);
	} else if (e === "kill") {
		const mine = ev.kp === 1;
		this.killFeed.unshift({
			id: this.nextKillId++, killer: ev.k, victim: ev.v, weapon: ev.w,
			isPlayerInvolved: mine || ev.vp === 1, isZone: !!ev.zone, isMelee: !!ev.melee, age: 0
		});
		if (this.killFeed.length > 5) this.killFeed.pop();
		if (mine) {
			this.matchStats.kills += 1;
			this.careerStats.xp += 25;
			this.careerStats.totalKills += 1;
			this.lastMatchKillXp += 25;
			saveCareerStats(this.careerStats);
			this.sound.playKill();
			this.hitstop = .07;
			this.killBanner = ev.melee ? `Убит ${ev.v} ножом (+25 XP)` : `Убит ${ev.v} (+25 XP)`;
			this.killBannerTimer = 2.6;
			this.trauma = Math.min(1, this.trauma + .28);
		}
	} else if (e === "explosion") {
		this.netExplosionFx(ev.x, ev.y, ev.r);
	} else if (e === "obs_hit") {
		const sp = this.spatialToPlayer(ev.x, ev.y);
		this.spawnBurst(ev.x, ev.y, "#d6d4cf", 4, 150);
		this.sound.playHit(sp.distance, ev.s || "stone", sp.pan);
	} else if (e === "ricochet") {
		this.spawnBurst(ev.x, ev.y, "#ffd166", 6, 190, 3);
		const sp = this.spatialToPlayer(ev.x, ev.y);
		this.sound.playRicochet(sp.distance, "wall", sp.pan);
	} else if (e === "pickup") {
		if (ev.you === 1 && ev.sid === NET.youId) this.sound.playPickup();
	} else if (e === "throw") {
		const sp = this.spatialToPlayer(ev.x, ev.y);
		if (sp.distance < 1000) this.sound.playShot("grenade", sp.distance, sp.pan);
	} else if (e === "airdrop") {
		this.soundBlips.push({ x: ev.x, y: ev.y, life: 6, maxLife: 6, kind: "airdrop" });
		this.sound.playAirdrop();
	} else if (e === "airdrop_landed") {
		this.spawnBurst(ev.x, ev.y, "#dfd6be", 14, 150, 6, 12);
		this.sound.playHit(this.distToCam(ev.x, ev.y), "wood");
	} else if (e === "smoke_popped") {
		this.spawnBurst(ev.x, ev.y, "#d6dde2", 14, 150, 12, 16);
		const sp = this.spatialToPlayer(ev.x, ev.y);
		this.sound.playSmoke(sp.distance, sp.pan);
	} else if (e === "bomb_plant") {
		this.sound.playBombPlant();
		this.killBanner = `БОМБА ЗАЛОЖЕНА НА ${ev.site}!`;
		this.killBannerTimer = 2.8;
	} else if (e === "bomb_defuse") {
		this.sound.playBombDefuse();
	} else if (e === "bomb_boom") {
		this.netExplosionFx(ev.x, ev.y, 440);
	} else if (e === "bomb_round" || e === "bomb_round_end") {
		if (ev.label) { this.killBanner = ev.label; this.killBannerTimer = 2.6; }
		else if (ev.round) { this.killBanner = `РАУНД ${ev.round}`; this.killBannerTimer = 2; }
	} else if (e === "join" || e === "left") {
		// ростер обновится снапшотом
	} else if (e === "respawn") {
		if (ev.sid === NET.youId) { /* состояние придёт снапшотом */ }
	} else if (e === "you_died") {
		if (this.netMatchOver) return;
		this.killerName = ev.killer;
		this.killerWeapon = ev.weapon;
		this.finalRank = ev.rank || 2;
		this.pendingOutcome = "defeat";
		this.endDelay = 1.0;
		this.timeScale = .4;
	} else if (e === "match_end") {
		if (this.netMatchOver) return;
		this.netMatchOver = true;
		this.finalRank = ev.rank || 1;
		this.winnerTeam = ev.winnerTeam || null;
		this.teamScoreBlue = ev.scoreBlue ?? this.teamScoreBlue;
		this.teamScoreRed = ev.scoreRed ?? this.teamScoreRed;
		this.roundWinsBlue = ev.winsBlue ?? this.roundWinsBlue;
		this.roundWinsRed = ev.winsRed ?? this.roundWinsRed;
		if (ev.outcome === "victory") {
			this.pendingOutcome = "victory";
			this.endDelay = .7;
			this.timeScale = .25;
			this.sound.playVictory();
			this.saveBest(this.getPlayer()?.kills ?? 0, this.mode === "br" ? 1 : 1);
			this.awardMatchEndXp(true, ev.kills || 0);
		} else {
			this.pendingOutcome = "defeat";
			this.endDelay = .7;
			this.timeScale = .4;
			if (!this.killerName) this.saveBest(this.getPlayer()?.kills ?? 0, ev.rank || 2);
			this.awardMatchEndXp(false, ev.kills || 0);
		}
	} else if (e === "map_reset") {
		// новая карта придёт сообщением "map"
	}
};
GameEngine.prototype.netExplosionFx = function(x, y, radius) {
	const sp = this.spatialToPlayer(x, y);
	const dist = sp.distance;
	this.sound.playExplosion(dist, sp.pan);
	this.soundBlips.push({ x, y, life: 1.1, maxLife: 1.1, kind: "explosion" });
	if (dist < 680) this.trauma = Math.min(1, this.trauma + (1 - dist / 680) * .9);
	if (dist < 420) this.hitstop = Math.max(this.hitstop, .045);
	this.rings.push({ x, y, r: 12, maxR: radius, life: .34, maxLife: .34 });
	this.decals.push({ x, y, r: radius * .36, color: "#2b241d", alpha: .55 });
	if (this.decals.length > 90) this.decals.shift();
	this.spawnBurst(x, y, "#ff9c2a", 20, 320, 6);
	this.spawnBurst(x, y, "#ffd95e", 14, 240, 4.5);
	this.spawnBurst(x, y, "#4a433d", 16, 170, 10, 18);
};
// ---------------------------------------------------------------- игровой цикл (онлайн)
GameEngine.prototype.netUpdate = function(rawDt) {
	const dt = Math.min(.05, Math.max(.001, rawDt)) * this.timeScale;
	this.worldTime += dt;
	this.trauma = Math.max(0, this.trauma - dt * 1.9);
	this.hitmarkerTimer = Math.max(0, this.hitmarkerTimer - dt);
	this.damageVignette = Math.max(0, this.damageVignette - dt * 1.8);
	if (this.killBannerTimer > 0) {
		this.killBannerTimer -= dt;
		if (this.killBannerTimer <= 0) this.killBanner = null;
	}
	this.updateParticles(dt);
	if (this.hitstop > 0) {
		this.hitstop = Math.max(0, this.hitstop - dt);
		return;
	}
	if (!this.netWorldReady) return;
	// пинг
	if (performance.now() - NET.lastPingSent > 2000) {
		NET.lastPingSent = performance.now();
		NET.send({ t: "ping", ts: NET.lastPingSent });
	}
	// ввод -> сервер (30 Гц)
	this.netSendInput(dt);
	const p = this.getPlayer();
	// локальный игрок
	if (p) {
		if (p.alive) {
			this.netLocalMove(p, dt);
			this.updateActorCommon(p, dt);
			// мягкая коррекция к серверной позиции
			if (p.netErrX || p.netErrY) {
				const k = Math.min(1, dt * 9);
				p.x += p.netErrX * k;
				p.y += p.netErrY * k;
				p.netErrX *= 1 - k;
				p.netErrY *= 1 - k;
				if (Math.abs(p.netErrX) < .6) p.netErrX = 0;
				if (Math.abs(p.netErrY) < .6) p.netErrY = 0;
			}
		} else {
			p.deathTimer += dt;
		}
	}
	// удалённые актёры
	for (const a of this.actors) {
		if (a === p) continue;
		if (!a.alive) {
			a.deathTimer += dt;
			continue;
		}
		if (a.netTx !== undefined) {
			const dErr = Math.hypot(a.netTx - a.x, a.netTy - a.y);
			if (dErr > 320) {
				a.x = a.netTx;
				a.y = a.netTy;
			} else {
				a.vx = (a.netTx - a.x) * 14;
				a.vy = (a.netTy - a.y) * 14;
			}
			if (a.netTa !== undefined) a.angle = lerpAngle(a.angle, a.netTa, Math.min(1, dt * 18));
		}
		this.updateActorCommon(a, dt);
	}
	// лут покачивается
	for (const item of this.loot) item.bobPhase += dt * 3.5;
	// пули летят локально (снапшот корректирует)
	for (const b of this.bullets) {
		b.prevX = b.x;
		b.prevY = b.y;
		b.x += b.vx * dt;
		b.y += b.vy * dt;
		b.dist += Math.hypot(b.vx, b.vy) * dt;
	}
	// гранады крутятся
	for (const g of this.grenades) g.angle += dt * 7;
	// дым растёт/тает локально
	for (let i = this.smokeClouds.length - 1; i >= 0; i--) {
		const sc = this.smokeClouds[i];
		sc.life -= dt;
		const age = sc.maxLife - sc.life;
		if (age < 1.1) sc.r = sc.maxR * (.28 + .72 * (age / 1.1));
		else if (sc.life < 2.2) sc.r = sc.maxR * (.55 + .45 * (sc.life / 2.2));
		else sc.r = sc.maxR;
		if (sc.life <= 0) this.smokeClouds.splice(i, 1);
	}
	for (let i = this.fireZones.length - 1; i >= 0; i--) {
		const f = this.fireZones[i];
		f.life -= dt;
		if (f.life <= 0) { this.fireZones.splice(i, 1); continue; }
		if (Math.random() < dt * 26) {
			const ang = Math.random() * Math.PI * 2;
			const rad = Math.random() * f.r * .85;
			this.spawnParticle(f.x + Math.cos(ang) * rad, f.y + Math.sin(ang) * rad, (Math.random() - .5) * 30, -40 - Math.random() * 55, 4 + Math.random() * 5, Math.random() < .45 ? "#ff9c2a" : Math.random() < .6 ? "#ffd95e" : "#e8542a", .4 + Math.random() * .4, .94, -6);
		}
	}
	// звуковые блипы
	for (let i = this.soundBlips.length - 1; i >= 0; i--) {
		this.soundBlips[i].life -= dt;
		if (this.soundBlips[i].life <= 0) this.soundBlips.splice(i, 1);
	}
	// килл-фид
	for (let i = this.killFeed.length - 1; i >= 0; i--) {
		this.killFeed[i].age += dt;
		if (this.killFeed[i].age > 6.5) this.killFeed.splice(i, 1);
	}
	// цифры урона
	for (let i = this.damageNumbers.length - 1; i >= 0; i--) {
		const dn = this.damageNumbers[i];
		dn.life -= dt;
		dn.y += dn.vy * dt;
		dn.vy *= Math.pow(.25, dt);
		if (dn.life <= 0) this.damageNumbers.splice(i, 1);
	}
	// зона — плавно к серверному состоянию
	if (this.netStorm && this.mode === "br") {
		const ns = this.netStorm;
		const s = this.storm;
		const k = Math.min(1, dt * 6);
		s.cx += (ns.cx - s.cx) * k;
		s.cy += (ns.cy - s.cy) * k;
		s.radius += (ns.radius - s.radius) * k;
		s.phase = ns.phase;
		s.timer = ns.timer;
		s.shrinking = ns.shrinking;
		s.dps = ns.dps;
	}
	// крыши
	for (const b of this.buildings) {
		const target = p && p.alive && p.insideBuildingId === b.id ? 0 : 1;
		b.roofAlpha += (target - b.roofAlpha) * Math.min(1, dt * 10);
	}
	// амбиент
	if (this.phase === "playing") {
		if (p && p.alive) {
			if (p.hp < 32) {
				this.heartbeatTimer -= dt;
				if (this.heartbeatTimer <= 0) {
					this.heartbeatTimer = .5 + p.hp / 32 * .6;
					this.sound.playHeartbeat();
				}
			} else this.heartbeatTimer = 0;
			const indoors = p.insideBuildingId !== null;
			const speedNorm = Math.min(1, Math.hypot(p.vx, p.vy) / 340);
			const surf = this.getSurfaceAt(p.x, p.y, p.insideBuildingId);
			let stormLevel = 0;
			const distOutside = Math.hypot(p.x - this.storm.cx, p.y - this.storm.cy) - this.storm.radius;
			if (distOutside >= 0) stormLevel = Math.min(1, .72 + distOutside / 520);
			else if (distOutside > -950) stormLevel = Math.pow(1 + distOutside / 950, 1.5) * .58;
			else if (this.storm.shrinking) stormLevel = .08;
			const windLevel = (indoors ? .14 : .36) + speedNorm * .18 + stormLevel * .42;
			const onGrass = surf === "grass" && !indoors;
			const grassLevel = p.inBush ? .32 + speedNorm * .62 : onGrass ? .14 + speedNorm * .48 + stormLevel * .18 : indoors ? 0 : .05;
			this.sound.updateAmbience(true, windLevel, stormLevel, grassLevel);
		} else this.sound.updateAmbience(true, .25, .05, .08);
	} else this.sound.updateAmbience(false, 0, 0, 0);
	// камера
	this.updateCamera(dt);
	// исход матча
	if (this.pendingOutcome) {
		this.endDelay -= dt;
		if (this.endDelay <= 0) {
			this.phase = this.pendingOutcome;
			this.pendingOutcome = null;
			this.timeScale = 1;
			document.body.dataset.state = "gameover";
			this.sound.setMusicState("paused");
			this.sound.updateAmbience(false, 0, 0, 0);
			this.keys.clear();
			this.mouseDown = false;
			this.emitHud();
		}
	}
	this.mouseJustPressed = false;
	this.hudTimer += dt;
	if (this.hudTimer >= .08) {
		this.hudTimer = 0;
		this.emitHud();
	}
};
// локальное движение (порт updatePlayerInput без стрельбы — сервер авторитетен)
GameEngine.prototype.netLocalMove = function(p, dt) {
	let mx = 0, my = 0;
	if (this.keys.has("KeyW") || this.keys.has("ArrowUp")) my -= 1;
	if (this.keys.has("KeyS") || this.keys.has("ArrowDown")) my += 1;
	if (this.keys.has("KeyA") || this.keys.has("ArrowLeft")) mx -= 1;
	if (this.keys.has("KeyD") || this.keys.has("ArrowRight")) mx += 1;
	const len = Math.hypot(mx, my);
	if (len > 0) { mx /= len; my /= len; }
	const slot = p.slots[p.activeSlot];
	const wDef = slot ? WEAPONS[slot.weaponId] : WEAPONS.fists;
	let speed = 265 * wDef.movePenalty;
	const moving = len > .01;
	if ((this.keys.has("ShiftLeft") || this.keys.has("ShiftRight")) && moving && !p.activeHeal && p.stamina > 2) speed *= 1.32;
	if (p.boost >= 50) speed *= 1.13;
	else if (p.boost > 0) speed *= 1.06;
	if (p.activeHeal) speed *= .45;
	if (isInRiver(p.x, p.y, this.riverPoints, this.riverHalfWidth, this.bridges)) speed *= .68;
	if (p.dashTimer > 0) {
		p.vx = p.dashVx;
		p.vy = p.dashVy;
		if (Math.random() < .7) this.spawnParticle(p.x, p.y, (Math.random() - .5) * 40, (Math.random() - .5) * 40, 5 + Math.random() * 3, "#d6cfb8", .28, .88, 12);
	} else {
		p.vx += (mx * speed - p.vx) * Math.min(1, dt * 16);
		p.vy += (my * speed - p.vy) * Math.min(1, dt * 16);
	}
	const worldX = this.camX + (this.mouseScreenX - this.viewW / 2) / this.camZoom;
	const worldY = this.camY + (this.mouseScreenY - this.viewH / 2) / this.camZoom;
	p.angle = Math.atan2(worldY - p.y, worldX - p.x);
};
// шаг реконсиляции: повтор входа от подтверждённой позиции
GameEngine.prototype.netReplayStep = function(vx, vy, x, y, h, dt) {
	let mx = 0, my = 0;
	if (h.k & 1) my -= 1;
	if (h.k & 4) my += 1;
	if (h.k & 2) mx -= 1;
	if (h.k & 8) mx += 1;
	const len = Math.hypot(mx, my);
	if (len > 0) { mx /= len; my /= len; }
	const p = this.getPlayer();
	const slot = p && p.slots[p.activeSlot];
	const wDef = slot ? WEAPONS[slot.weaponId] : WEAPONS.fists;
	let speed = 265 * wDef.movePenalty;
	if ((h.k & 16) && len > 0 && !p.activeHeal && p.stamina > 2) speed *= 1.32;
	if (p.boost >= 50) speed *= 1.13;
	else if (p.boost > 0) speed *= 1.06;
	if (p.activeHeal) speed *= .45;
	if (isInRiver(x, y, this.riverPoints, this.riverHalfWidth, this.bridges)) speed *= .68;
	if (p.dashTimer > 0) {
		vx = p.dashVx; vy = p.dashVy;
	} else {
		vx += (mx * speed - vx) * Math.min(1, dt * 16);
		vy += (my * speed - vy) * Math.min(1, dt * 16);
	}
	x += vx * dt;
	y += vy * dt;
	return { vx, vy, x, y };
};
// отправка ввода на сервер
GameEngine.prototype.netSendInput = function(dt) {
	this.netInputT = (this.netInputT || 0) + dt;
	const interval = 1 / 30;
	if (this.netInputT < interval) return;
	const step = this.netInputT;
	this.netInputT = 0;
	const keys = this.keys;
	let k = 0;
	if (keys.has("KeyW") || keys.has("ArrowUp")) k |= 1;
	if (keys.has("KeyA") || keys.has("ArrowLeft")) k |= 2;
	if (keys.has("KeyS") || keys.has("ArrowDown")) k |= 4;
	if (keys.has("KeyD") || keys.has("ArrowRight")) k |= 8;
	if (keys.has("ShiftLeft") || keys.has("ShiftRight")) k |= 16;
	const p = this.getPlayer();
	const angle = p ? p.angle : 0;
	NET.seq++;
	NET.hist.push({ seq: NET.seq, dt: step, k, a: angle });
	if (NET.hist.length > 40) NET.hist.shift();
	NET.send({
		t: "input", s: NET.seq, k, a: angle,
		f: this.mouseDown && !this.mapExpanded ? 1 : 0,
		ad: this.adsToggle ? 1 : 0,
		fk: this.mode === "bomb" && keys.has("KeyF") ? 1 : 0
	});
};
// клавиши-действия в онлайн-режиме
GameEngine.prototype.netHandleKey = function(code) {
	const p = this.getPlayer();
	if (!p) return;
	if (code === "Digit1") NET.act("slot", { i: 0 });
	else if (code === "Digit2") NET.act("slot", { i: 1 });
	else if (code === "Digit3") NET.act("slot", { i: 2 });
	else if (code === "Digit4") NET.act("slot", { i: 3 });
	else if (code === "KeyR") { NET.act("reload"); if (p.slots[p.activeSlot]) this.sound.playReload(); }
	else if (code === "KeyF") NET.act("interact");
	else if (code === "KeyQ" || code === "Digit7") NET.act("heal", { k: "bandage" });
	else if (code === "KeyE" || code === "Digit8") NET.act("heal", { k: "medkit" });
	else if (code === "KeyX" || code === "Digit9") NET.act("heal", { k: "soda" });
	else if (code === "KeyZ" || code === "Digit0") NET.act("heal", { k: "painkiller" });
	else if (code === "KeyG") {
		if (p.meds.frag > 0 && p.slots[3]) { NET.act("slot", { i: 3 }); NET.act("throw", { k: "frag" }); }
	} else if (code === "KeyH") NET.act("throw", { k: "smoke" });
	else if (code === "KeyC") NET.act("throw", { k: "molotov" });
	else if (code === "Space") {
		let dx = 0, dy = 0;
		if (this.keys.has("KeyW") || this.keys.has("ArrowUp")) dy -= 1;
		if (this.keys.has("KeyS") || this.keys.has("ArrowDown")) dy += 1;
		if (this.keys.has("KeyA") || this.keys.has("ArrowLeft")) dx -= 1;
		if (this.keys.has("KeyD") || this.keys.has("ArrowRight")) dx += 1;
		const ang = dx || dy ? Math.atan2(dy, dx) : p.angle;
		NET.act("dash", { ang });
		if (p.dashCooldown <= 0 && p.stamina >= 24) this.sound.playDash();
	} else if (code === "KeyV") {
		if (this.canActorScope(p)) {
			this.adsToggle = !this.adsToggle;
			if (this.adsToggle) this.snapDefaultScopeIdx(p);
			this.emitHud();
		}
	}
};
GameEngine.prototype.netClick = function() {
	// одиночный клик ЛКМ: полуавто просит отдельное действие
	const p = this.getPlayer();
	if (!p || !p.alive) return;
	const slot = p.slots[p.activeSlot];
	const wid = slot ? slot.weaponId : "fists";
	const def = WEAPONS[wid];
	if (wid === "fists" || !def.auto) NET.act("fire");
};
GameEngine.prototype.netWheel = function(deltaY) {
	const p = this.getPlayer();
	if (!p || !p.alive) return;
	const available = [];
	for (let i = 0; i < 4; i++) if (p.slots[i]) available.push(i);
	if (available.length <= 1) return;
	const nextIdx = (Math.max(0, available.indexOf(p.activeSlot)) + (deltaY > 0 ? 1 : -1) + available.length) % available.length;
	NET.act("slot", { i: available[nextIdx] });
};

// ======================= UI: браузер серверов (CS 1.6 style) =======================
function NetServersBrowser({ open, onClose, onConnect }) {
	const [servers, setServers] = import_react.useState(null);
	const [err, setErr] = import_react.useState(null);
	const [sel, setSel] = import_react.useState(null);
	const [urlInput, setUrlInput] = import_react.useState("");
	const [urlEditing, setUrlEditing] = import_react.useState(false);
	import_react.useEffect(() => {
		if (!open) return;
		let alive = true;
		const load = async () => {
			try {
				const list = await NET.fetchServers();
				if (!alive) return;
				setServers(list);
				setErr(null);
			} catch (e) {
				if (!alive) return;
				setErr("Список серверов недоступен");
				setServers(null);
			}
		};
		load();
		const t = window.setInterval(load, 5000);
		return () => { alive = false; window.clearInterval(t); };
	}, [open]);
	import_react.useEffect(() => {
		if (open) { NET.init(); setUrlInput(NET.base || location.origin || ""); }
	}, [open]);
	if (!open) return null;
	const applyUrl = () => {
		let u = (urlInput || "").trim();
		if (u && !/^https?:\/\//.test(u)) u = "http://" + u;
		u = u.replace(/\/+$/, "");
		try {
			if (u === location.origin) localStorage.removeItem("rubezh_server_base");
			else localStorage.setItem("rubezh_server_base", u);
		} catch {}
		NET.base = u;
		setUrlEditing(false);
		setServers(null);
	};
	const connect = (srv) => {
		onClose();
		onConnect(Object.assign({}, srv, { mode: "online:" + srv.id }));
	};
	const totalPlayers = (servers || []).reduce((n, s) => n + (s.players || 0), 0);
	return /* @__PURE__ */ import_jsx_runtime.jsx("div", {
		className: "sb-overlay",
		onClick: onClose,
		children: /* @__PURE__ */ import_jsx_runtime.jsxs("div", {
			className: "sb-window",
			onClick: (e) => e.stopPropagation(),
			children: [
				/* @__PURE__ */ import_jsx_runtime.jsxs("div", {
					className: "sb-titlebar",
					children: [
						/* @__PURE__ */ import_jsx_runtime.jsx(IconGlobe, { className: "h-5 w-5", style: { color: "#f7d25e" } }),
						/* @__PURE__ */ import_jsx_runtime.jsx("span", { children: "Паблики — Rubezh Online" }),
						/* @__PURE__ */ import_jsx_runtime.jsx("span", { className: "sb-title-sub", children: `онлайн: ${totalPlayers}` }),
						/* @__PURE__ */ import_jsx_runtime.jsx("button", {
							type: "button",
							className: "sb-close",
							onClick: onClose,
							"aria-label": "Закрыть",
							children: "×"
						})
					]
				}),
				/* @__PURE__ */ import_jsx_runtime.jsxs("div", {
					className: "sb-toolbar",
					children: [
						/* @__PURE__ */ import_jsx_runtime.jsxs("div", {
							className: "sb-search",
							children: [
								/* @__PURE__ */ import_jsx_runtime.jsx(IconSearch, { className: "h-4 w-4" }),
								/* @__PURE__ */ import_jsx_runtime.jsx("input", {
									value: urlEditing ? urlInput : (NET.base || "—"),
									onChange: (e) => { setUrlEditing(true); setUrlInput(e.target.value); },
									onKeyDown: (e) => { if (e.key === "Enter") applyUrl(); },
									placeholder: "адрес сервера, например app.onreza.ru",
									spellCheck: false
								})
							]
						}),
						urlEditing ? /* @__PURE__ */ import_jsx_runtime.jsx("button", {
							type: "button",
							className: "sb-btn",
							onClick: applyUrl,
							children: "Сохранить"
						}) : /* @__PURE__ */ import_jsx_runtime.jsx("button", {
							type: "button",
							className: "sb-btn",
							onClick: () => { setUrlEditing(true); setUrlInput(NET.base || location.origin || ""); },
							children: "Изменить"
						})
					]
				}),
				/* @__PURE__ */ import_jsx_runtime.jsx("div", {
					className: "sb-table-wrap",
					children: servers === null
						? /* @__PURE__ */ import_jsx_runtime.jsxs("div", {
							className: "sb-load",
							children: [ /* @__PURE__ */ import_jsx_runtime.jsx(IconRadio, { className: "sb-ico-lg", style: { width: 26, height: 26, color: "#f7d25e" } }), err || "Загрузка списка серверов…"]
						})
						: /* @__PURE__ */ import_jsx_runtime.jsxs("table", {
							className: "sb-table",
							children: [
								/* @__PURE__ */ import_jsx_runtime.jsx("thead", {
									children: /* @__PURE__ */ import_jsx_runtime.jsx("tr", {
										children: [
											/* @__PURE__ */ import_jsx_runtime.jsx("th", { children: "Сервер" }),
											/* @__PURE__ */ import_jsx_runtime.jsx("th", { children: "Режим" }),
											/* @__PURE__ */ import_jsx_runtime.jsx("th", { children: "Карта" }),
											/* @__PURE__ */ import_jsx_runtime.jsx("th", { children: "Игроки" }),
											/* @__PURE__ */ import_jsx_runtime.jsx("th", { children: "" })
										]
									})
								}),
								/* @__PURE__ */ import_jsx_runtime.jsx("tbody", {
									children: servers.map((srv) => /* @__PURE__ */ import_jsx_runtime.jsxs("tr", {
										className: `sb-row${sel === srv.id ? " selected" : ""}${srv.isFun ? " fun" : ""}`,
										onClick: () => setSel(srv.id),
										onDoubleClick: () => connect(srv),
										children: [
											/* @__PURE__ */ import_jsx_runtime.jsxs("td", {
												children: [
													/* @__PURE__ */ import_jsx_runtime.jsxs("div", {
														className: "sb-name",
														children: [
															srv.isFun ? /* @__PURE__ */ import_jsx_runtime.jsx(IconStar, { className: "h-3.5 w-3.5", style: { color: "#f7d25e", display: "inline" } }) : null,
															" ",
															srv.name
														]
													}),
													/* @__PURE__ */ import_jsx_runtime.jsxs("div", {
														className: "sb-map-sub",
														children: [srv.isFun ? "FunRubezh" : "Rubezh Public", " · тик 30 Гц"]
													})
												]
											}),
											/* @__PURE__ */ import_jsx_runtime.jsx("td", { children: srv.modeLabel || srv.mode }),
											/* @__PURE__ */ import_jsx_runtime.jsx("td", { children: srv.mapName || "—" }),
											/* @__PURE__ */ import_jsx_runtime.jsxs("td", { children: [/* @__PURE__ */ import_jsx_runtime.jsx(IconUsers, { className: "h-3.5 w-3.5", style: { display: "inline" } }), " ", srv.players, " / ", srv.maxPlayers] }),
											/* @__PURE__ */ import_jsx_runtime.jsx("td", {
												children: /* @__PURE__ */ import_jsx_runtime.jsx("button", {
													type: "button",
													className: "sb-btn",
													onClick: (e) => { e.stopPropagation(); connect(srv); },
													children: "Играть"
												})
											})
										]
									}, srv.id))
								})
							]
						})
				}),
				/* @__PURE__ */ import_jsx_runtime.jsxs("div", {
					className: "sb-info-grid",
					children: [
						/* @__PURE__ */ import_jsx_runtime.jsx(IconChevron, { className: "h-4 w-4" }),
						/* @__PURE__ */ import_jsx_runtime.jsx("span", { children: "Двойной клик по серверу — быстрое подключение. Прогресс и настройки хранятся локально." })
					]
				})
			]
		})
	});
}
