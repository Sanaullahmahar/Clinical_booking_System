/* Chat and booking widget. Add it to any website with one line:
   <script src="https://YOUR-SERVER/widget.js" defer></script>            */
(() => {
  const server = new URL(document.currentScript.src).origin;
  const session = Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, "0")).join("");
  const host = document.createElement("div");
  const root = host.attachShadow({ mode: "open" });  // keeps our styles and the website's styles apart
  root.innerHTML = `
<style>
  :host { --ink:#3a1020; --action:#8e1b3a; --gum:#f6c3c8; --pale:#fdf1f2; --mint:#d3eee1; --line:#e3cdd1; --muted:#75525c; }
  * { box-sizing:border-box; }
  [hidden] { display:none !important; }
  .launch, .panel { font:16px/1.5 Figtree, system-ui, sans-serif; color:var(--ink); position:fixed; z-index:9999; }
  .launch { right:20px; bottom:20px; background:var(--action); color:#fff; border:0; border-radius:26px; padding:14px 22px; font-weight:600; cursor:pointer; box-shadow:0 6px 20px rgba(58,16,32,.3); }
  .panel { right:20px; bottom:20px; width:392px; height:min(660px, calc(100dvh - 40px)); background:#fff; border-radius:18px; box-shadow:0 16px 50px rgba(58,16,32,.32); display:flex; flex-direction:column; overflow:hidden; }
  .top { background:var(--gum); padding:14px 16px 0; }
  .title { display:flex; justify-content:space-between; align-items:start; gap:12px; }
  .title strong { display:block; font-size:17px; line-height:1.3; }
  .title span { font-size:14px; }
  .close { background:none; border:0; color:inherit; font-size:26px; line-height:1; padding:4px 8px; cursor:pointer; }
  .tabs { display:flex; gap:4px; margin-top:12px; }
  .tabs button { font:inherit; font-size:15px; color:inherit; background:none; border:0; padding:9px 14px; border-radius:10px 10px 0 0; cursor:pointer; }
  .tabs button[aria-selected=true] { background:#fff; font-weight:600; }
  .view { flex:1; min-height:0; overflow-y:auto; padding:16px; }
  .chat { display:flex; flex-direction:column; padding:0; }
  .log { flex:1; min-height:0; overflow-y:auto; padding:16px; display:flex; flex-direction:column; gap:10px; }
  .msg { max-width:85%; padding:9px 13px; border-radius:14px; white-space:pre-wrap; overflow-wrap:anywhere; }
  .bot { background:var(--pale); align-self:flex-start; border-bottom-left-radius:3px; }
  .me { background:var(--action); color:#fff; align-self:flex-end; border-bottom-right-radius:3px; }
  .quick { display:flex; flex-wrap:wrap; gap:8px; }
  .ask { display:flex; gap:8px; padding:12px; border-top:1px solid var(--line); }
  form.stack { display:grid; gap:12px; }
  label { display:grid; gap:4px; font-size:14px; color:var(--muted); }
  input, select { font:inherit; font-size:16px; color:var(--ink); width:100%; padding:10px; border:1px solid #a47f88; border-radius:8px; background:#fff; }
  .main { font:inherit; font-weight:600; background:var(--action); color:#fff; border:0; border-radius:8px; padding:11px 16px; cursor:pointer; }
  .plain { font:inherit; font-size:15px; background:#fff; color:var(--action); border:1px solid var(--action); border-radius:8px; padding:8px 12px; cursor:pointer; }
  button:disabled { opacity:.5; cursor:default; }
  .card { background:var(--mint); border-radius:12px; padding:14px 16px; margin-bottom:14px; }
  .log .card { margin:0; }
  .card.off { background:#ececee; }
  .card strong { display:block; font-size:17px; margin-bottom:4px; }
  .card .code { font-size:20px; font-weight:700; letter-spacing:.06em; }
  .row { display:flex; gap:8px; flex-wrap:wrap; }
  .error { color:#a3150f; margin:0; font-size:15px; }
  .error:empty { display:none; }
  .hint { margin:0 0 14px; color:var(--muted); font-size:15px; }
  :focus-visible { outline:3px solid #1f7a5a; outline-offset:2px; }
  @media (max-width:520px) { .panel { inset:0; width:auto; height:100dvh; border-radius:0; } }
</style>
<button class="launch" type="button">Chat or book</button>
<section class="panel" role="dialog" aria-label="Chat and booking" hidden>
  <div class="top">
    <div class="title"><div><strong id="name">Book a visit</strong><span>AI receptionist, replies any time</span></div>
      <button class="close" type="button" aria-label="Close">&times;</button></div>
    <div class="tabs" role="tablist">
      <button role="tab" data-tab="chat">Chat</button><button role="tab" data-tab="book">Book</button><button role="tab" data-tab="mine">My booking</button>
    </div>
  </div>
  <div class="view chat" data-view="chat">
    <div class="log" role="log" aria-live="polite"></div>
    <form class="ask"><input maxlength="500" autocomplete="off" aria-label="Your message" placeholder="Type a message"><button class="main">Send</button></form>
  </div>
  <div class="view" data-view="book" hidden></div>
  <div class="view" data-view="mine" hidden></div>
</section>`;

  const $ = s => root.querySelector(s);
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text) n.textContent = text;  // textContent, so nobody can inject HTML
    if (tag === "button") n.type = "button";
    return n;
  };
  const day = d => new Date(d + "T00:00").toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });
  const clock = t => new Date("2000-01-01T" + t).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });

  async function api(path, data) {
    let res;
    try {
      res = await fetch(server + path, data && {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
    } catch { throw new Error("No connection. Check your internet and try again."); }
    const out = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof out.detail === "string" ? out.detail : "That didn't work. Check the details and try again.");
    return out;
  }
  const info = () => api("/api/info");

  function card(b, title) {
    const heading = title || { booked: "Appointment booked", cancelled: "Appointment cancelled", completed: "Visit completed", no_show: "Missed appointment" }[b.status];
    const c = el("div", "card" + (b.status === "booked" ? "" : " off"));
    c.append(el("strong", "", heading), el("div", "", `${b.service} with ${b.doctor}`),
             el("div", "", `${day(b.date)}, ${clock(b.time)}`), el("div", "", b.name));
    if (b.status === "booked") c.append(el("div", "code", b.code), el("div", "", "Keep this code to change or cancel."));
    return c;
  }

  /* form helpers */
  function field(form, label, node) {
    const l = el("label", "", label);
    node.required = true; l.append(node); form.append(l);
    return node;
  }
  const options = (select, list) => select.replaceChildren(...list.map(([v, t]) => new Option(t, v)));
  function form(button) {
    const f = el("form", "stack"), error = el("p", "error"), go = el("button", "main", button);
    error.setAttribute("role", "alert"); go.type = "submit";
    return { f, error, go, end: () => f.append(error, go) };
  }
  async function fillTimes(select, go, error, query, keep) {
    const ticket = select.ticket = {};  // ignore an old answer if the choice changed meanwhile
    go.disabled = true;
    try {
      const found = await api("/api/times?" + new URLSearchParams(query));
      if (select.ticket !== ticket) return;
      const times = [...new Set(found.map(s => s.time))];
      options(select, times.length ? times.map(t => [t, clock(t)]) : [["", "Fully booked, try another date"]]);
      if (times.includes(keep)) select.value = keep;
      go.disabled = !times.length;
    } catch (e) { if (select.ticket === ticket) error.textContent = e.message; }
  }

  /* Book tab */
  async function showBook(want = {}) {
    const view = $("[data-view=book]");
    view.replaceChildren(el("p", "hint", "Loading..."));
    let data;
    try { data = await info(); } catch (e) { return view.replaceChildren(el("p", "error", e.message)); }
    const { f, error, go, end } = form("Book appointment");
    const service = field(f, "Service", el("select")), doctor = field(f, "Doctor", el("select"));
    const date = field(f, "Date", el("select")), time = field(f, "Time", el("select"));
    const name = field(f, "Patient's full name", el("input")), phone = field(f, "Phone", el("input"));
    doctor.required = false; name.autocomplete = "name"; phone.type = "tel"; phone.autocomplete = "tel";
    end();
    options(service, data.services.map(s => [s.name, `${s.name}, ${s.price}`]));
    if (want.service) service.value = want.service;

    const loadTimes = keep => {
      const query = { service: service.value, date: date.value };
      if (doctor.value) query.doctor = doctor.value;
      return fillTimes(time, go, error, query, keep);
    };
    const loadDates = keep => {
      const able = doctor.value ? [doctor.value] : data.doctors.filter(d => d.services.includes(service.value)).map(d => d.name);
      const old = keep || date.value;
      options(date, data.days.filter(d => d.doctors.some(n => able.includes(n))).map(d => [d.date, day(d.date)]));
      if ([...date.options].some(o => o.value === old)) date.value = old;
    };
    const loadDoctors = keep => {
      const able = data.doctors.filter(d => d.services.includes(service.value));
      options(doctor, [...(able.length > 1 ? [["", "First available"]] : []), ...able.map(d => [d.name, `${d.name}, ${d.role}`])]);
      if (able.some(d => d.name === keep)) doctor.value = keep;
    };
    service.onchange = () => { error.textContent = ""; loadDoctors(doctor.value); loadDates(); loadTimes(time.value); };
    doctor.onchange = () => { error.textContent = ""; loadDates(); loadTimes(time.value); };
    date.onchange = () => { error.textContent = ""; loadTimes(time.value); };
    f.onsubmit = async e => {
      e.preventDefault(); error.textContent = ""; go.disabled = true;
      try {
        const b = await api("/api/book", { service: service.value, doctor: doctor.value || null, date: date.value,
                                           time: time.value, name: name.value, phone: phone.value });
        const again = el("button", "plain", "Book another");
        again.onclick = () => showBook();
        view.replaceChildren(card(b), again); again.focus();
        document.dispatchEvent(new Event("clinic:changed"));
      } catch (err) { await loadTimes(time.value); error.textContent = err.message; }
    };
    loadDoctors(want.doctor); loadDates(want.date);
    view.replaceChildren(f);
    await loadTimes(want.time);
  }

  /* My booking tab */
  function showMine() {
    const view = $("[data-view=mine]"), { f, error, go, end } = form("Find booking");
    const code = field(f, "Booking code", el("input")), phone = field(f, "Phone used to book", el("input"));
    code.maxLength = 12; code.autocomplete = "off"; phone.type = "tel"; phone.autocomplete = "tel";
    end();
    f.onsubmit = async e => {
      e.preventDefault(); error.textContent = ""; go.disabled = true;
      const who = { code: code.value, phone: phone.value };
      try { manage(await api("/api/find", who), who); } catch (err) { error.textContent = err.message; }
      go.disabled = false;
    };
    view.replaceChildren(el("p", "hint", "Enter your code to change or cancel an appointment."), f);
  }
  function manage(b, who, title) {
    const view = $("[data-view=mine]"), row = el("div", "row"), error = el("p", "error");
    error.setAttribute("role", "alert");
    const back = el("button", "plain", "Find another booking"); back.onclick = showMine;
    view.replaceChildren(card(b, title || (b.status === "booked" ? "Your appointment" : "")), row, error);
    if (b.status !== "booked") return row.append(back);
    const move = el("button", "plain", "Change time"), cancel = el("button", "plain", "Cancel appointment");
    row.append(move, cancel, back);
    cancel.onclick = () => {
      const yes = el("button", "main", "Yes, cancel it"), no = el("button", "plain", "Keep it");
      no.onclick = () => manage(b, who);
      yes.onclick = async () => {
        yes.disabled = true;
        try { manage(await api("/api/cancel", who), who); document.dispatchEvent(new Event("clinic:changed")); }
        catch (e) { error.textContent = e.message; yes.disabled = false; }
      };
      row.replaceChildren(yes, no); yes.focus();
    };
    move.onclick = async () => {
      let data;
      try { data = await info(); } catch (e) { return error.textContent = e.message; }
      const { f, error: problem, go, end } = form("Save new time");
      const date = field(f, "New date", el("select")), time = field(f, "New time", el("select"));
      const keep = el("button", "plain", "Keep current time"); keep.onclick = () => manage(b, who);
      end(); f.append(keep);
      options(date, data.days.filter(d => d.doctors.includes(b.doctor)).map(d => [d.date, day(d.date)]));
      const load = () => fillTimes(time, go, problem, { service: b.service, doctor: b.doctor, date: date.value });
      date.onchange = () => { problem.textContent = ""; load(); };
      f.onsubmit = async e => {
        e.preventDefault(); go.disabled = true;
        try {
          manage(await api("/api/reschedule", { ...who, date: date.value, time: time.value }), who, "Time changed");
          document.dispatchEvent(new Event("clinic:changed"));
        } catch (err) { await load(); problem.textContent = err.message; }
      };
      row.replaceWith(f); await load(); date.focus();
    };
  }

  /* Chat tab */
  const log = $(".log"), ask = $(".ask"), text = $(".ask input"), sendButton = $(".ask button");
  const add = node => { log.append(node); log.scrollTop = log.scrollHeight; return node; };
  const say = (t, who = "bot") => add(el("div", "msg " + who, t));
  async function send(message) {
    message = message.trim();
    if (!message || sendButton.disabled) return;
    $(".quick")?.remove();
    say(message, "me"); text.value = ""; sendButton.disabled = true;
    const wait = say("Typing...");
    try {
      const out = await api("/api/chat", { session_id: session, message });
      wait.remove(); say(out.reply);
      if (out.booking) {
        add(card(out.booking, out.event === "Moved" ? "Time changed" : ""));
        document.dispatchEvent(new Event("clinic:changed"));
      }
      if (out.show_form) {
        const b = el("button", "plain", "Open booking form");
        b.onclick = () => open({ tab: "book" });
        add(b);
      }
    } catch (e) { wait.remove(); say(e.message); }
    sendButton.disabled = false; text.focus();
  }
  ask.onsubmit = e => { e.preventDefault(); send(text.value); };
  say("Assalam o Alaikum! I can answer questions, book a visit or change one. English ya Roman Urdu, jaise aap chahein.");
  const quick = add(el("div", "quick"));
  ["Book a checkup", "What does cleaning cost?", "Kal kaun se doctor hain?"].forEach(q => {
    const b = el("button", "plain", q); b.onclick = () => send(q); quick.append(b);
  });

  /* open, close, tabs */
  const panel = $(".panel"), launch = $(".launch");
  function tab(name) {
    root.querySelectorAll("[data-tab]").forEach(b => b.setAttribute("aria-selected", b.dataset.tab === name));
    root.querySelectorAll("[data-view]").forEach(v => v.hidden = v.dataset.view !== name);
  }
  function open(want = {}) {
    panel.hidden = false; launch.hidden = true;
    const name = want.tab || "chat";
    tab(name);
    if (name === "book") showBook(want);
    if (name === "mine") showMine();
    (name === "chat" ? text : $(`[data-tab=${name}]`)).focus();
  }
  function close() { panel.hidden = true; launch.hidden = false; launch.focus(); }
  root.querySelectorAll("[data-tab]").forEach(b => b.onclick = () => open({ tab: b.dataset.tab }));
  launch.onclick = () => open();
  $(".close").onclick = close;
  panel.onkeydown = e => { if (e.key === "Escape") close(); };
  info().then(d => { $("#name").textContent = d.name; }).catch(() => {});
  document.body.append(host);
  window.ClinicChat = { open };
})();
