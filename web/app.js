"use strict";
const tg = window.Telegram?.WebApp;
tg?.ready(); tg?.expand();
const initData = tg?.initData || new URLSearchParams(location.hash.slice(1)).get("tgWebAppData") || "";
const view = document.getElementById("view");
let me, current = "home", stack = [];

// Matn har doim textContent orqali qo'yiladi (XSS himoyasi)
function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== null && value !== undefined) node[key] = value;
  }
  node.append(...children.flat(Infinity).filter((c) => c !== null && c !== false && c !== undefined));
  return node;
}

function toast(text) {
  const box = document.getElementById("toast");
  box.textContent = text; box.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (box.hidden = true), 3500);
}

const cache = new Map();
async function api(path, method = "GET", body) {
  if (method !== "GET") {
    const result = await request(path, method, body);
    cache.clear();
    return result;
  }
  if (path.startsWith("/slots") || !cache.has(path)) return fetchCached(path);
  const old = cache.get(path);
  fetchCached(path).then((data) => {
    const typing = document.activeElement?.matches?.("input, select, textarea");
    if (!stack.length && !typing && JSON.stringify(data) !== JSON.stringify(old)) return reload();
  }).catch(() => {});
  return old;
}

async function fetchCached(path) {
  const data = await request(path);
  cache.set(path, data);
  return data;
}

async function request(path, method = "GET", body) {
  const response = await fetch("/api" + path, {
    method,
    headers: { "Content-Type": "application/json", "X-Init-Data": initData },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : "Ma'lumotlarni tekshiring");
  }
  return data;
}

const ask = (text) => new Promise((done) =>
  tg?.initData && tg.isVersionAtLeast("6.2") ? tg.showConfirm(text, done) : done(window.confirm(text)));

const guard = (fn) => async (...args) => {
  try { await fn(...args); } catch (error) { toast(error.message); }
};

const button = (text, onclick, className = "") => h("button", { type: "button", className, onclick: guard(onclick) }, text);
const card = (...children) => h("div", { className: "card" }, ...children);
const muted = (text) => h("div", { className: "muted" }, text);
const field = (label, props, tag = "input") => {
  const input = h(tag, props);
  return { input, node: h("label", {}, label, input) };
};
const pad = (n) => String(n).padStart(2, "0");
// Sana klinika vaqt mintaqasida (qurilma mintaqasi emas)
const isoDay = (d = new Date()) => d.toLocaleDateString("sv-SE", { timeZone: "Asia/Tashkent" });
const STATUS = { booked: "Kutilmoqda", done: "Yakunlandi", cancelled: "Bekor qilingan", no_show: "Kelmadi" };
const chip = (status) => h("span", { className: `chip ${status}` }, STATUS[status]);
const initials = (name) => name.replace(/^(Dr\.?|Dok\.?)\s*/i, "").split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
const svgIcon = (path) => {
  const box = document.createElement("span"); box.className = "ico";
  box.innerHTML = `<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${path}</svg>`;
  return box;  // path doimiy matn, foydalanuvchi ma'lumoti emas
};
const ICONS = {
  cal: '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M8 3v4M16 3v4M3 10h18"/>',
  doc: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.5-6 8-6s8 2 8 6"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.5-6 8-6s8 2 8 6"/>',
  home: '<path d="M3 11l9-8 9 8v10H3z"/>', clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  check: '<circle cx="12" cy="12" r="9"/><path d="M8 12l3 3 5-6"/>', x: '<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>',
  chev: '<path d="M9 5l7 7-7 7"/>', plus: '<path d="M12 5v14M5 12h14"/>', search: '<circle cx="11" cy="11" r="7"/><path d="M21 21l-5-5"/>',
  steth: '<path d="M6 3v6a4 4 0 008 0V3M10 13v2a5 5 0 0010 0v-2"/><circle cx="20" cy="11" r="2"/>',
};
const icon = (name) => svgIcon(ICONS[name]);

// ---------- navigatsiya ----------
const ROLE = { admin: "Admin", doctor: "Shifokor" };
let latest = 0;
const homeTab = () => ({ patient: "phome", guest: "ghome" }[me.role] || "home");
async function render(title, build) {
  const turn = ++latest;
  const nodes = await build();
  if (turn !== latest) return;  // foydalanuvchi boshqa bo'limga o'tib ketgan
  document.getElementById("title").textContent = ROLE[me.role] ? `${ROLE[me.role]} · ${title}` : title;
  const atHome = !stack.length && current === homeTab();
  document.getElementById("back").hidden = atHome;
  if (tg?.isVersionAtLeast?.("6.1")) atHome ? tg.BackButton.hide() : tg.BackButton.show();
  view.replaceChildren(...nodes.flat().filter(Boolean));
  window.scrollTo(0, 0);
}
let screen;
const show = guard(async (title, build) => { screen = [title, build]; await render(title, build); });
const open = (title, build) => { stack.push(screen); return show(title, build); };
const back = () => { const previous = stack.pop(); return previous ? show(...previous) : go(homeTab()); };
const reload = () => render(...screen);

function form(fields, submitText, onSubmit) {
  const submit = h("button", { className: "wide" }, submitText);
  return h("form", {
    onsubmit: guard(async (event) => {
      event.preventDefault();
      submit.disabled = true;  // ikki marta bosishdan himoya
      try { await onSubmit(); } finally { submit.disabled = false; }
    }),
  }, fields, submit);
}

// ---------- qabullar ----------
function appointmentCard(a) {
  const actions = [];
  if (a.status === "booked") {
    const started = new Date(a.start_at) <= new Date();
    const change = (status, question) => async () => {
      if (!(await ask(question))) return;
      await api(`/appointments/${a.id}/status`, "PUT", { status });
      await reload();
    };
    if (started) {
      actions.push(button("Yakunlandi", change("done", "Qabul yakunlandimi?")),
                   button("Kelmadi", change("no_show", "Bemor kelmadimi?"), "ghost"));
    }
    if (me.role === "admin") {
      actions.push(button("Ko'chirish", () => open("Qabulni ko'chirish", () => moveView(a)), "ghost"),
                   button("Bekor qilish", change("cancelled", "Qabul bekor qilinsinmi?"), "danger"));
    }
  }
  return card(h("div", { className: "line" }, h("b", { className: "time" }, a.start_at.slice(11, 16)),
                h("div", { className: "grow" }, h("b", {}, a.patient), muted(`${a.doctor} · ${a.phone}`)),
                chip(a.status)),
              actions.length ? h("div", { className: "row" }, actions) : null);
}

let pickedDay = isoDay();
async function appointmentsView() {
  const list = await api(`/appointments?day=${pickedDay}`);
  const day = field("Sana", { type: "date", value: pickedDay });
  day.input.onchange = guard(async () => { pickedDay = day.input.value || isoDay(); await reload(); });
  return [day.node,
    me.role === "admin" ? button("+ Qabulga yozish", () => open("Yangi qabul", bookView), "wide") : null,
    list.length ? list.map(appointmentCard) : card(muted("Bu kunda qabul yo'q."))];
}

function slotPicker(doctorId) {
  const day = field("Sana", { type: "date", value: pickedDay, min: isoDay(), required: true });
  const time = field("Bo'sh vaqt", { required: true }, "select");
  const refresh = guard(async () => {
    time.input.replaceChildren();
    if (!doctorId() || !day.input.value) return;
    const slots = await api(`/slots?doctor_id=${doctorId()}&day=${day.input.value}`);
    time.input.replaceChildren(...(slots.length
      ? slots.map((s) => h("option", { value: s }, s))
      : [h("option", { value: "" }, "Bo'sh vaqt yo'q")]));
  });
  day.input.onchange = refresh;
  return { nodes: [day.node, time.node], refresh, value: () => `${day.input.value}T${time.input.value}:00`, day: day.input };
}

async function bookView(preset) {
  const doctors = (await api("/doctors")).filter((d) => d.active);
  const doctor = field("Shifokor", { required: true }, "select");
  doctor.input.append(...doctors.map((d) => h("option", { value: d.id }, `${d.name} (${d.specialty})`)));
  const patient = field("Bemor", { required: true }, "select");
  const search = field("Bemorni qidirish (ism yoki telefon)", { type: "search", value: preset?.name || "" });
  const find = guard(async () => {
    const { items } = await api(`/patients?q=${encodeURIComponent(search.input.value)}`);
    patient.input.replaceChildren(...items.map((p) => h("option", { value: p.id }, `${p.name} ${p.phone}`)));
  });
  search.input.oninput = () => { clearTimeout(find.timer); find.timer = setTimeout(find, 300); };
  const picker = slotPicker(() => doctor.input.value);
  doctor.input.onchange = picker.refresh;
  await Promise.all([find(), picker.refresh()]);
  return [form([search.node, patient.node, doctor.node, picker.nodes], "Qabulga yozish", async () => {
    await api("/appointments", "POST", {
      doctor_id: Number(doctor.input.value), patient_id: Number(patient.input.value), start_at: picker.value() });
    pickedDay = picker.day.value;
    toast("Qabul yozildi");
    await back();
  })];
}

async function moveView(a) {
  const picker = slotPicker(() => a.doctor_id);
  await picker.refresh();
  return [card(h("b", {}, a.patient), muted(`${a.doctor}, hozir: ${a.start_at.replace("T", " ").slice(0, 16)}`)),
    form(picker.nodes, "Ko'chirish", async () => {
      await api(`/appointments/${a.id}/move`, "PUT", { start_at: picker.value() });
      pickedDay = picker.day.value;
      toast("Qabul ko'chirildi");
      await back();
    })];
}

// ---------- bemorlar ----------
let query = "", page = 1;
async function patientsView() {
  const list = h("div");
  const search = field("Qidirish", { type: "search", value: query, placeholder: "Ism yoki telefon" });
  const fill = guard(async () => {
    const { items, more } = await api(`/patients?q=${encodeURIComponent(query)}&page=${page}`);
    list.replaceChildren(...items.map((p) => card(
      h("b", {}, p.name),
      muted(`${p.phone}${p.birth_date ? " · " + p.birth_date : ""}${p.linked ? " · eslatma ulangan" : ""}`),
      p.note ? muted(p.note) : null,
      me.role === "admin" ? h("div", { className: "row" },
        button("Tahrirlash", () => open("Bemorni tahrirlash", () => patientForm(p)), "ghost"),
        button("Qabulga yozish", () => open("Yangi qabul", () => bookView(p)))) : null)),
      h("div", { className: "row" },
        page > 1 ? button("← Oldingi", () => { page--; return fill(); }, "ghost") : "",
        more ? button("Keyingi →", () => { page++; return fill(); }, "ghost") : ""));
    if (!items.length) list.prepend(card(muted("Bemor topilmadi.")));
  });
  search.input.oninput = () => {
    clearTimeout(fill.timer);
    fill.timer = setTimeout(() => { query = search.input.value; page = 1; fill(); }, 300);
  };
  await fill();
  return [me.role === "admin" ? button("+ Yangi bemor", () => open("Yangi bemor", () => patientForm()), "wide") : null,
          search.node, list];
}

async function patientForm(p) {
  const name = field("Ism familiya", { required: true, maxLength: 100, value: p?.name || "" });
  const phone = field("Telefon", { required: true, type: "tel", value: p?.phone || "+998" });
  const birth = field("Tug'ilgan sana", { type: "date", value: p?.birth_date || "" });
  const note = field("Tibbiy izoh (faqat zarur bo'lsa)", { maxLength: 500, value: p?.note || "" }, "textarea");
  const consent = h("input", { type: "checkbox", checked: !!p?.consent });
  return [form([name.node, phone.node, birth.node, note.node,
                h("label", {}, consent, "Bemor ma'lumot saqlashga rozi")], "Saqlash", async () => {
    await api(p ? `/patients/${p.id}` : "/patients", p ? "PUT" : "POST", {
      name: name.input.value, phone: phone.input.value, birth_date: birth.input.value || null,
      note: note.input.value, consent: consent.checked });
    toast("Saqlandi");
    await back();
  })];
}

// ---------- shifokorlar ----------
const DAYS = ["Du", "Se", "Ch", "Pa", "Ju", "Sh", "Ya"];
async function doctorsView() {
  const doctors = await api("/doctors");
  return [button("+ Yangi shifokor", () => open("Yangi shifokor", () => doctorForm()), "wide"),
    doctors.map((d) => card(
      h("b", {}, d.name + (d.active ? "" : " (faol emas)")),
      muted(`${d.specialty} · ${d.work_start}–${d.work_end} · ${[...d.work_days].map((i) => DAYS[i]).join(", ")}`),
      h("div", { className: "row" },
        button("Tahrirlash", () => open("Shifokorni tahrirlash", () => doctorForm(d)), "ghost"),
        button("Ta'til kunlari", () => open(`${d.name}: ta'til`, () => vacationsView(d)), "ghost"),
        button("O'chirish", async () => {
          if (!(await ask(`${d.name} o'chirilsinmi?`))) return;
          const { deleted } = await api(`/doctors/${d.id}`, "DELETE");
          toast(deleted ? "Shifokor o'chirildi" : "Qabullar tarixi bor, shifokor nofaol qilindi");
          await reload();
        }, "danger"))))];
}

async function doctorForm(d) {
  const name = field("Ism familiya", { required: true, value: d?.name || "" });
  const spec = field("Mutaxassisligi", { required: true, value: d?.specialty || "" });
  const tid = field("Telegram ID (shifokor kirishi uchun, ixtiyoriy)", { type: "number", value: d?.telegram_id || "" });
  const from = field("Ish boshlanishi", { type: "time", required: true, value: d?.work_start || "09:00" });
  const to = field("Ish tugashi", { type: "time", required: true, value: d?.work_end || "17:00" });
  const slot = field("Bitta qabul (daqiqa)", { type: "number", min: 5, max: 240, value: d?.slot_minutes || 30 });
  const days = DAYS.map((label, i) => {
    const input = h("input", { type: "checkbox", checked: (d?.work_days || "012345").includes(String(i)) });
    return { input, node: h("label", {}, input, label) };
  });
  const active = h("input", { type: "checkbox", checked: d ? d.active : true });
  return [form([name.node, spec.node, tid.node, from.node, to.node, slot.node,
                h("h2", {}, "Ish kunlari"), h("div", { className: "row" }, days.map((x) => x.node)),
                h("label", {}, active, "Faol")], "Saqlash", async () => {
    if (d?.active && !active.checked && !(await ask("Shifokor faolsizlantirilsinmi?"))) return;
    await api(d ? `/doctors/${d.id}` : "/doctors", d ? "PUT" : "POST", {
      name: name.input.value, specialty: spec.input.value,
      telegram_id: tid.input.value ? Number(tid.input.value) : null,
      work_start: from.input.value, work_end: to.input.value, slot_minutes: Number(slot.input.value),
      work_days: days.map((x, i) => (x.input.checked ? i : "")).join(""), active: active.checked });
    toast("Saqlandi");
    await back();
  })];
}

async function vacationsView(d) {
  const list = await api(`/doctors/${d.id}/vacations`);
  const from = field("Boshlanish", { type: "date", required: true });
  const to = field("Tugash", { type: "date", required: true });
  return [form([from.node, to.node], "Ta'til qo'shish", async () => {
      await api(`/doctors/${d.id}/vacations`, "POST", { start_date: from.input.value, end_date: to.input.value });
      await reload();
    }),
    list.map((v) => card(h("b", {}, `${v.start_date} – ${v.end_date}`), h("div", { className: "row" },
      button("O'chirish", async () => {
        if (!(await ask("Ta'til o'chirilsinmi?"))) return;
        await api(`/vacations/${v.id}`, "DELETE");
        await reload();
      }, "danger"))))];
}

// ---------- boshqaruv paneli ----------
function tile(kind, iconName, label, now, before, goodWhenUp = true) {
  const diff = now - before;
  const sign = diff > 0 ? "↑ +" : diff < 0 ? "↓ −" : "• ";
  const delta = h("span", { className: "delta " + (diff === 0 ? "" : (diff > 0) === goodWhenUp ? "good" : "bad") },
                  `${sign}${Math.abs(diff)}`);
  return h("div", { className: `tile ${kind}` }, icon(iconName), h("div", { className: "tlabel" }, label),
           h("div", { className: "tnum" }, h("b", {}, String(now)), delta));
}

async function homeView() {
  const [list, dash] = await Promise.all([api(`/appointments?day=${isoDay()}`), api("/dashboard")]);
  const t = dash.today, y = dash.yesterday;
  const total = (x) => x.booked + x.done + x.no_show;
  return [
    h("div", { className: "tiles" },
      tile("blue", "cal", "Bugungi qabullar", total(t), total(y)),
      tile("amber", "clock", "Kutilmoqda", t.booked, y.booked),
      tile("green", "check", "Kelganlar", t.done, y.done),
      tile("rose", "x", "Bekor qilingan", t.cancelled, y.cancelled, false)),
    h("div", { className: "sec" }, h("h2", {}, "Bugungi qabullar"),
      h("a", { href: "#", onclick: (e) => { e.preventDefault(); go("appointments"); } }, "Barchasi →")),
    list.length ? list.map(appointmentCard) : card(muted("Bugun qabul yo'q.")),
    me.role === "admin" ? button("+ Bemor qo'shish", () => open("Yangi bemor", () => patientForm()), "wide") : null];
}

let range;
async function reportsView() {
  range ||= { start: isoDay().slice(0, 8) + "01", end: isoDay() };
  const report = await api(`/reports?start=${range.start}&end=${range.end}`);
  const from = field("Dan", { type: "date", value: range.start, required: true });
  const to = field("Gacha", { type: "date", value: range.end, required: true });
  return [form([from.node, to.node], "Ko'rsatish", async () => {
      range = { start: from.input.value, end: to.input.value };
      await reload();
    }),
    h("div", { className: "stats" },
      Object.entries(STATUS).map(([key, label]) => card(h("b", {}, report.by_status[key] || 0), muted(label))),
      card(h("b", {}, report.new_patients), muted("Yangi bemorlar"))),
    h("h2", {}, "Shifokorlar bo'yicha"),
    report.by_doctor.map((d) => card(`${d.name}: ${d.count} ta`)),
    button("O'zgarishlar tarixi", () => open("Tarix", auditView), "ghost wide")];
}

async function auditView() {
  return (await api("/audit")).map((r) => card(h("b", {}, r.action),
    muted(`${r.at.replace("T", " ")} · ID ${r.actor_id} · ${r.details}`)));
}

// ---------- bemor va mehmon oynalari ----------
const fmt = (iso) => `${iso.slice(8, 10)}.${iso.slice(5, 7)}.${iso.slice(0, 4)} · ${iso.slice(11, 16)}`;
const WD = ["Ya", "Du", "Se", "Ch", "Pa", "Ju", "Sh"];

function listCard(iconName, tone, title, sub, onclick) {
  return h("button", { type: "button", className: "listcard", onclick: guard(onclick) },
    h("span", { className: `ico big ${tone}` }, icon(iconName)),
    h("span", { className: "grow" }, h("b", {}, title), h("span", { className: "muted block" }, sub)),
    icon("chev"));
}

// Kun va vaqt tugmalari: bo'sh vaqtlar serverdan olinadi
function chipPicker(doctorId, startDay) {
  let day = startDay || isoDay(), time = "";
  const days = h("div", { className: "chips scroll" });
  const times = h("div", { className: "chips wrap" });
  const info = muted("");
  const drawDays = () => {
    const out = [];
    for (let i = 0; i < 14; i++) {
      const d = new Date(`${isoDay()}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + i);
      const iso = d.toISOString().slice(0, 10);
      out.push(h("button", { type: "button", className: "dchip" + (iso === day ? " on" : ""),
        onclick: guard(async () => { day = iso; time = ""; drawDays(); await drawTimes(); }) },
        h("small", {}, WD[d.getUTCDay()]), h("b", {}, pad(d.getUTCDate())), h("small", {}, pad(d.getUTCMonth() + 1))));
    }
    days.replaceChildren(...out);
  };
  const drawTimes = async () => {
    const slots = await api(`/slots?doctor_id=${doctorId}&day=${day}`);
    info.textContent = slots.length ? "Bo'sh vaqtni tanlang" : "Bu kunda bo'sh vaqt yo'q";
    times.replaceChildren(...slots.map((s) => h("button", { type: "button", className: "tchip" + (s === time ? " on" : ""),
      onclick: () => { time = s; [...times.children].forEach((c) => c.classList.toggle("on", c.textContent === s)); } }, s)));
  };
  drawDays();
  return { node: h("div", {}, days, info, times), load: drawTimes, value: () => (time ? `${day}T${time}:00` : null) };
}

async function myBookView(doctorId) {
  const doctors = await api("/doctors");
  const d = doctors.find((x) => x.id === doctorId);
  if (!d) return [card(muted("Shifokor topilmadi."))];
  const start = d.next_free ? d.next_free.slice(0, 10) : isoDay();
  const picker = chipPicker(d.id, start);
  await picker.load();
  const patient = field("Kim uchun", { required: true }, "select");
  patient.input.append(...me.patients.map((p) => h("option", { value: p.id }, p.name)));
  return [
    card(h("div", { className: "line" }, h("span", { className: "avatar" }, initials(d.name)),
      h("div", { className: "grow" }, h("b", {}, d.name), muted(d.specialty)))),
    me.patients.length > 1 ? patient.node : null,
    h("h2", {}, "Kun va vaqt"), picker.node,
    button("Qabulga yozilish", async () => {
      const when = picker.value();
      if (!when) return toast("Vaqtni tanlang");
      if (!(await ask(`${d.name}\n${fmt(when)}\nQabulga yozilasizmi?`))) return;
      await api("/my/appointments", "POST", { doctor_id: d.id, patient_id: Number(patient.input.value), start_at: when });
      toast("Qabulga yozildingiz");
      await go("mine");
    }, "wide sticky")];
}

async function moveMine(a) {
  const doctors = await api("/doctors");
  const d = doctors.find((x) => x.name === a.doctor && x.specialty === a.specialty);
  if (!d) return [card(muted("Shifokor topilmadi."))];
  const picker = chipPicker(d.id, a.start_at.slice(0, 10) >= isoDay() ? a.start_at.slice(0, 10) : isoDay());
  await picker.load();
  return [card(h("b", {}, a.doctor), muted(`Hozirgi vaqt: ${fmt(a.start_at)}`)), h("h2", {}, "Yangi vaqt"), picker.node,
    button("Ko'chirish", async () => {
      const when = picker.value();
      if (!when) return toast("Vaqtni tanlang");
      if (!(await ask(`Qabul ${fmt(when)} ga ko'chirilsinmi?`))) return;
      await api(`/my/appointments/${a.id}/move`, "PUT", { start_at: when });
      toast("Qabul ko'chirildi");
      await back();
    }, "wide sticky")];
}

function myAppointmentCard(a, upcoming) {
  return card(
    h("div", { className: "line" }, h("span", { className: "avatar" }, initials(a.doctor)),
      h("div", { className: "grow" }, h("b", {}, a.doctor),
        muted(`${a.specialty}${me.patients.length > 1 ? " · " + a.patient : ""}`), muted(fmt(a.start_at))),
      chip(a.status)),
    upcoming ? h("div", { className: "row" },
      button("Ko'chirish", () => open("Qabulni ko'chirish", () => moveMine(a)), "ghost"),
      button("Bekor qilish", async () => {
        if (!(await ask("Qabul bekor qilinsinmi?"))) return;
        await api(`/my/appointments/${a.id}/cancel`, "PUT");
        toast("Qabul bekor qilindi");
        await reload();
      }, "danger")) : null);
}

async function myHomeView() {
  const upcoming = (await api("/my/appointments")).filter((a) => a.upcoming).reverse();
  return [
    h("div", { className: "hero" }, h("div", {}, h("h2", {}, "Assalomu alaykum"),
      muted("Sizning sog'lig'ingiz biz uchun muhim!")), icon("steth")),
    h("button", { type: "button", className: "bigcard", onclick: guard(() => open("Shifokorni tanlang", () => pdocsView(true))) },
      icon("cal"), h("span", { className: "grow" }, h("b", {}, "Qabulga yozilish"),
        h("span", { className: "block small" }, "Shifokorga onlayn yoziling")), icon("chev")),
    listCard("doc", "blue", "Shifokorlar", "Mutaxassislar ro'yxati", () => go("pdocs")),
    listCard("cal", "teal", "Mening qabullarim", "Sizning rejalashtirilgan qabullaringiz", () => go("mine")),
    upcoming.length ? [h("h2", {}, "Yaqin qabul"), myAppointmentCard(upcoming[0], false)] : null];
}

async function myAppointmentsView() {
  const list = await api("/my/appointments");
  const upcoming = list.filter((a) => a.upcoming).reverse();
  const past = list.filter((a) => !a.upcoming);
  return [
    button("+ Qabulga yozilish", () => open("Shifokorni tanlang", () => pdocsView(true)), "wide"),
    h("h2", {}, "Kelgusi"),
    upcoming.length ? upcoming.map((a) => myAppointmentCard(a, true)) : card(muted("Kelgusi qabul yo'q.")),
    h("h2", {}, "Tarix"),
    past.length ? past.map((a) => myAppointmentCard(a, false)) : card(muted("Hali qabullar bo'lmagan."))];
}

let docQuery = "", docSpec = "";
async function pdocsView(selectable) {
  const doctors = await api("/doctors");
  const canBook = me.role === "patient";
  const list = h("div");
  const chips = h("div", { className: "chips scroll" });
  const specs = [...new Set(doctors.map((d) => d.specialty))].sort();
  const search = h("input", { type: "search", placeholder: "Shifokor yoki mutaxassislik", value: docQuery });
  const fill = () => {
    const q = docQuery.trim().toLowerCase();
    const found = doctors.filter((d) => (!docSpec || d.specialty === docSpec)
      && (!q || `${d.name} ${d.specialty}`.toLowerCase().includes(q)));
    chips.replaceChildren(...["", ...specs].map((sp) => h("button", { type: "button",
      className: "tchip" + (sp === docSpec ? " on" : ""), onclick: () => { docSpec = sp; fill(); } }, sp || "Hammasi")));
    list.replaceChildren(...(found.length ? found.map((d) => card(
      h("div", { className: "line top" }, h("span", { className: "avatar big" }, initials(d.name)),
        h("div", { className: "grow" }, h("b", {}, d.name), muted(d.specialty),
          d.next_free ? h("div", { className: "muted" }, `Eng yaqin: ${d.next_free.slice(8, 10)}.${d.next_free.slice(5, 7)} ${d.next_free.slice(11)}`)
                      : h("div", { className: "muted" }, "Yaqin kunlarda bo'sh vaqt yo'q"),
          h("div", { className: "hours" }, icon("clock"), `${d.work_start} – ${d.work_end}`,
            h("span", { className: "live" }, h("i"), "Faol")))),
      canBook ? button("Tanlash", () => open("Qabulga yozilish", () => myBookView(d.id)), "wide") : null))
      : [card(muted("Shifokor topilmadi."))]));
  };
  search.oninput = () => { docQuery = search.value; fill(); };
  fill();
  return [h("div", { className: "searchbox" }, icon("search"), search), chips, list,
    canBook ? h("div", { className: "note" }, "Tanlagan shifokoringiz bilan qulay vaqtda qabulga yozilasiz") : null];
}
const publicDoctorsView = () => pdocsView(false);

async function profileView() {
  return [h("h2", {}, "Profil"),
    ...me.patients.map((p) => card(h("div", { className: "line" }, h("span", { className: "avatar" }, initials(p.name)),
      h("div", { className: "grow" }, h("b", {}, p.name), muted(p.phone))))),
    card(muted("Eslatmalar Telegram bot orqali yuboriladi. Qabulni shu ilovada yoki bot ichida boshqarishingiz mumkin."))];
}

// Telegram o'z oynasida raqamni so'raydi va javobni imzolaydi
const askContact = () => new Promise((done, fail) => {
  if (!tg?.requestContact || !tg.isVersionAtLeast("6.9")) {
    return fail(new Error("Telegram ilovasini yangilang yoki bot ichida ro'yxatdan o'ting"));
  }
  tg.requestContact((sent, result) => sent && result?.response
    ? done(result.response) : fail(new Error("Raqam yuborilmadi")));
});

async function guestHomeView() {
  const first = field("Ismingiz", { required: true, minLength: 2, maxLength: 40, autocomplete: "given-name" });
  const last = field("Familiyangiz", { required: true, minLength: 2, maxLength: 39, autocomplete: "family-name" });
  const consent = h("input", { type: "checkbox", required: true });
  return [
    card(h("b", {}, "Ro'yxatdan o'tish"),
      form([first.node, last.node, muted("Telefon raqamingizni keyingi oynada Telegram orqali tasdiqlaysiz."), h("label", {}, consent,
        "Ism va telefonim qabulni tashkil qilish uchun saqlanishiga roziman")],
      "📱 Raqamni yuborib ro'yxatdan o'tish", async () => {
        const contact = await askContact();
        await api("/register", "POST", { name: `${first.input.value.trim()} ${last.input.value.trim()}`, consent: consent.checked, contact });
        me = await api("/me");
        toast("Ro'yxatdan o'tdingiz");
        await go("phome");
      })),
    h("h2", {}, "Shifokorlar"),
    ...(await publicDoctorsView())];
}

const STAFF = ["admin", "doctor"];
const TABS = [
  ["home", "home", "Bosh sahifa", homeView, STAFF], ["appointments", "cal", "Qabullar", appointmentsView, STAFF],
  ["patients", "user", "Bemorlar", patientsView, STAFF], ["doctors", "doc", "Shifokorlar", doctorsView, ["admin"]],
  ["reports", "cal", "Hisobot", reportsView, ["admin"]],
  ["phome", "home", "Bosh sahifa", myHomeView, ["patient"]], ["mine", "cal", "Qabullarim", myAppointmentsView, ["patient"]],
  ["pdocs", "doc", "Shifokorlar", pdocsView, ["patient"]], ["profile", "user", "Profil", profileView, ["patient"]],
  ["ghome", "home", "Bosh sahifa", guestHomeView, ["guest"]]];

function go(id) {
  current = id; stack = [];
  const tabs = TABS.filter((t) => t[4].includes(me.role));
  const menu = document.getElementById("menu");
  menu.hidden = tabs.length < 2;
  menu.replaceChildren(...tabs.map(([key, iconName, label]) =>
    h("button", { className: key === current ? "on" : "", onclick: () => go(key) }, icon(iconName), h("span", {}, label))));
  const tab = tabs.find((t) => t[0] === id);
  view.replaceChildren(card(muted("Yuklanmoqda…")));
  return show(tab[2], tab[3]);
}

document.getElementById("back").onclick = back;
if (tg?.isVersionAtLeast?.("6.1")) tg.BackButton.onClick(back);
guard(async () => {
  try { me = await api("/me"); }
  catch (error) { view.replaceChildren(card(error.message)); return; }
  document.body.classList.add(me.role);
  await go(homeTab());
})();