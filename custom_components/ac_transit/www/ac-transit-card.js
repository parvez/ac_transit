/**
 * Dashboard cards for the AC Transit integration: a stop, the next buses, and
 * a map with the live buses. They find your stops by themselves.
 *
 * Plain JavaScript with no build step. The integration loads this file into
 * Home Assistant's frontend by itself; nothing has to be added as a resource.
 */

// While it starts, Home Assistant replaces the browser's list of elements. Cards
// defined before that are lost ("Configuration error"), and this file can load
// first. So nothing below runs until Home Assistant's own element is there. The
// time limit is for pages without it, such as a dashboard on a Cast device.
await Promise.race([
  customElements.whenDefined("home-assistant"),
  new Promise((resolve) => setTimeout(resolve, 5000)),
]);

const DOCS = "https://github.com/parvez/ac_transit#the-cards";
const PLATFORM = "ac_transit";
const MINUTE = 60000;

const CSS = `
  :host { display: block; }
  ha-card { overflow: hidden; height: 100%; box-sizing: border-box; }
  .head { display: flex; gap: 12px; align-items: center; width: 100%; padding: 14px 16px 10px;
    background: none; border: 0; font: inherit; color: var(--primary-text-color); text-align: start; cursor: pointer; }
  .head:focus-visible, summary:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
  .route { flex: none; min-width: 32px; padding: 4px 8px; border-radius: 8px; text-align: center;
    font-size: 18px; font-weight: 700; background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .names { min-width: 0; }
  .title { font-size: 16px; font-weight: 500; overflow-wrap: anywhere; }
  .stop { font-size: 13px; color: var(--secondary-text-color); overflow-wrap: anywhere; }
  .buses { list-style: none; margin: 0; padding: 0 16px 8px; }
  .buses + .buses { border-top: 1px solid var(--divider-color); padding-top: 4px; }
  .bus { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 0 10px; align-items: baseline; padding: 6px 0; font-size: 15px; }
  .clock { min-width: 5.6em; font-variant-numeric: tabular-nums; font-weight: 500; white-space: nowrap; }
  .wait { font-variant-numeric: tabular-nums; }
  .where { grid-column: 2 / -1; font-size: 13px; color: var(--secondary-text-color); overflow-wrap: anywhere; }
  .status { font-size: 13px; color: var(--secondary-text-color); white-space: nowrap; }
  .left { color: var(--secondary-text-color); }
  .left .clock { font-weight: 400; }
  .first .clock, .first .wait { font-size: 19px; font-weight: 600; }
  .first .clock { min-width: 4.42em; }
  .live { color: var(--success-color, #2e7d32); font-weight: 500; }
  .live::before { content: ""; display: inline-block; width: 7px; height: 7px; margin-inline-end: 5px; border-radius: 50%; background: currentColor; }
  .canceled .clock { text-decoration: line-through; font-weight: 400; }
  .canceled .status { color: var(--error-color, #c62828); font-weight: 500; }
  .first-note { padding-top: 14px !important; }
  .note { padding: 4px 16px 14px; font-size: 14px; color: var(--secondary-text-color); }
  .alert { border-top: 1px solid var(--divider-color); padding: 10px 16px; font-size: 14px; overflow-wrap: anywhere; }
  .alert summary { cursor: pointer; font-weight: 500; }
  .alert summary::marker, .alert .mark { color: var(--warning-color, #b26a00); }
  .alert p { margin: 6px 0 0; white-space: pre-line; color: var(--secondary-text-color); }
  .alert a { color: var(--primary-color); }
  .stop-section + .stop-section { border-top: 8px solid var(--divider-color); }
  .row { display: flex; gap: 12px; align-items: center; width: 100%; padding: 10px 16px; box-sizing: border-box;
    background: none; border: 0; font: inherit; color: var(--primary-text-color); text-align: start; cursor: pointer; }
  .row + .row { border-top: 1px solid var(--divider-color); }
  .row:focus-visible { outline: 2px solid var(--primary-color); outline-offset: -2px; }
  .row .names { flex: 1; }
  .due { flex: none; text-align: end; }
  .due .in { font-size: 22px; font-weight: 600; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .due .at { font-size: 13px; color: var(--secondary-text-color); white-space: nowrap; }
  .due .at.live { color: var(--success-color, #2e7d32); }
  .map { height: 340px; }
  .map > * { display: block; height: 100%; }
  .on-map { border-bottom: 1px solid var(--divider-color); padding: 10px 16px; font-size: 13px; color: var(--secondary-text-color); }
`;

/** Make an element. Text is always set as text, never as HTML. */
function el(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children.filter((child) => child !== null && child !== undefined && child !== ""));
  return node;
}

/** The start of the day a time is in, in Home Assistant's time zone. */
function dayOf(time, zone) {
  return new Intl.DateTimeFormat("en-CA", { timeZone: zone }).format(time);
}

function clock(time, hass) {
  const zone = hass.config?.time_zone;
  const format = hass.locale?.time_format;
  const options = { hour: "numeric", minute: "2-digit", timeZone: zone };
  if (format === "12") options.hour12 = true;
  if (format === "24") options.hourCycle = "h23";
  const language = format === "system" ? undefined : hass.locale?.language;
  const text = new Intl.DateTimeFormat(language, options).format(time);
  if (dayOf(time, zone) === dayOf(Date.now(), zone)) return text;
  const weekday = new Intl.DateTimeFormat(language, { weekday: "short", timeZone: zone }).format(time);
  return `${weekday} ${text}`;
}

function duration(minutes) {
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`;
}

/** How early or late a live bus is, when it's worth saying. */
function lateness(bus) {
  if (bus.status !== "live" || !bus.scheduled) return "";
  const minutes = Math.round((new Date(bus.time) - new Date(bus.scheduled)) / MINUTE);
  if (minutes >= 2) return `${minutes} min late`;
  if (minutes <= -2) return `${-minutes} min early`;
  return "";
}

/** Your stops' sensors: the chosen one, or all of them. */
function stopIds(hass, config) {
  if (config.entity) return [config.entity];
  return Object.values(hass.entities ?? {})
    .filter((entity) => entity.platform === PLATFORM && entity.translation_key === "next_bus" && !entity.hidden)
    .map((entity) => entity.entity_id)
    .sort();
}

/** What all cards share. A card says what it shows in _content(). */
class BaseCard extends HTMLElement {
  setConfig(config) {
    if (config.entity && typeof config.entity !== "string") throw new Error("entity must be an entity ID");
    this._config = config;
    this._shown = undefined;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  connectedCallback() {
    // The minutes count down between updates.
    this._timer = setInterval(() => { this._shown = undefined; this._render(); }, 15000);
    this._shown = undefined;
    this._render();
  }

  disconnectedCallback() { clearInterval(this._timer); }

  getGridOptions() { return { columns: 12, min_columns: 6 }; }

  static getStubConfig() { return {}; }

  static form(...fields) {
    const labels = {
      entity: "Stop", title: "Title", show_previous: "Show the previous buses", show_alerts: "Show service alerts",
      show_next: "Show the next buses under the map", height: "Height of the map",
    };
    return {
      schema: [{ name: "entity", selector: { entity: { integration: PLATFORM, domain: "sensor" } } }, ...fields],
      computeLabel: (field) => labels[field.name],
      computeHelper: (field) => (field.name === "entity" ? "Leave empty for all your stops." : undefined),
    };
  }

  /** The part of the card that's redrawn. */
  _target(card) { return card; }

  _render() {
    if (!this._config || !this._hass) return;
    const ids = stopIds(this._hass, this._config);
    const key = [this._hass.locale, ids.length, ...ids.map((id) => this._hass.states[id]), ...this._watch()];
    if (this._shown?.length === key.length && key.every((part, i) => part === this._shown[i])) return;
    this._shown = key;

    if (!this.shadowRoot) {
      this.attachShadow({ mode: "open" }).append(el("style", "", CSS), document.createElement("ha-card"));
    }
    const root = this.shadowRoot;
    // Opened alerts stay open, and the focus stays where it was.
    const open = new Set([...root.querySelectorAll("details[open]")].map((node) => node.dataset.title));
    const focused = root.activeElement?.dataset.focus;
    const content = ids.length
      ? this._content(ids)
      : [el("div", "note first-note", "Add a stop under Settings > Devices & services > AC Transit.")];
    this._target(root.querySelector("ha-card")).replaceChildren(...content);
    for (const node of root.querySelectorAll("details")) node.open = open.has(node.dataset.title);
    if (focused) [...root.querySelectorAll("[data-focus]")].find((node) => node.dataset.focus === focused)?.focus();
  }

  /** Other things that must be the same to skip drawing again. */
  _watch() { return []; }

  _moreInfo(entityId) {
    this.dispatchEvent(new CustomEvent("hass-more-info", { bubbles: true, composed: true, detail: { entityId } }));
  }

  /** One line per stop with its next bus. */
  _rows(ids) {
    return ids.map((id) => {
      const attributes = this._hass.states[id]?.attributes;
      if (!attributes?.upcoming) return el("div", "note first-note", `${attributes?.friendly_name ?? id} isn't available right now.`);
      const now = Date.now();
      const bus = attributes.upcoming.find((item) => item.status !== "canceled" && new Date(item.time) > now - MINUTE);
      const minutes = bus ? Math.max(0, Math.floor((new Date(bus.time) - now) / MINUTE)) : 0;
      const time = bus ? clock(new Date(bus.time), this._hass) : "";
      const names = el("span", "names",
        el("div", "title", bus?.destination ? `To ${bus.destination}` : attributes.stop_name),
        el("div", "stop", bus?.destination ? attributes.stop_name : ""));
      const due = bus
        ? el("span", "due", el("div", "in", minutes < 1 ? "now" : duration(minutes)),
          el("div", `at${bus.status === "live" ? " live" : ""}`, [time, lateness(bus)].filter(Boolean).join(", ")))
        : el("span", "due", el("div", "at", "No buses"));
      const route = bus?.route ?? attributes.route;
      const row = el("button", "row", route ? el("span", "route", route) : null, names, due);
      row.type = "button";
      row.dataset.focus = id;
      row.addEventListener("click", () => this._moreInfo(id));
      return row;
    });
  }
}

/* ---------- Stop: previous and next buses, alerts ---------- */

class StopCard extends BaseCard {
  getCardSize() { return 6; }

  static getConfigForm() {
    return this.form(
      { name: "title", selector: { text: {} } },
      { name: "show_previous", default: true, selector: { boolean: {} } },
      { name: "show_alerts", default: true, selector: { boolean: {} } },
    );
  }

  _content(ids) {
    return ids.map((id) => el("div", "stop-section", ...this._stop(id)));
  }

  _stop(id) {
    const state = this._hass.states[id];
    if (!state) return [el("div", "note first-note", `${id} doesn't exist.`)];
    const { upcoming, previous = [], alerts = [], route, stop, stop_name: stopName, live_times: live } = state.attributes;
    if (!upcoming) return [el("div", "note first-note", `${state.attributes.friendly_name ?? id} isn't available right now.`)];

    const now = Date.now();
    const next = upcoming.filter((bus) => new Date(bus.time) > now - MINUTE);
    const all = [...next, ...previous];
    const destinations = new Set(all.map((bus) => bus.destination));
    const one = route && destinations.size === 1 ? [...destinations][0] : "";
    const content = [this._head(id, route, one, stopName, stop)];

    if (this._config.show_previous !== false && previous.length) {
      content.push(el("ul", "buses", ...previous.map((bus) => this._left(bus, now, route, one))));
    }
    if (next.length) {
      const first = next.find((bus) => bus.status !== "canceled");
      content.push(el("ul", "buses", ...next.map((bus) => this._next(bus, now, route, one, bus === first))));
    } else {
      content.push(el("div", "note", "No buses in the coming days."));
    }
    if (live === "unavailable") content.push(el("div", "note", "Live times aren't available. These are from the timetable."));
    if (this._config.show_alerts !== false) content.push(...alerts.map((alert) => this._alert(alert)));
    return content;
  }

  _head(id, route, destination, stopName, stop) {
    const title = (this._config.entity && this._config.title) || (destination ? `To ${destination}` : stopName);
    const under = title === stopName ? `Stop ${stop}` : `${stopName} (${stop})`;
    const names = el("span", "names", el("div", "title", title), el("div", "stop", under));
    const head = el("button", "head", route ? el("span", "route", route) : null, names);
    head.type = "button";
    head.dataset.focus = id;
    head.addEventListener("click", () => this._moreInfo(id));
    return head;
  }

  /** The route and destination of a bus, when the heading doesn't say them. */
  _where(bus, route, one) {
    if (one) return null;
    const text = [route ? "" : bus.route, bus.destination].filter(Boolean).join(" → ");
    return text ? el("div", "where", text) : null;
  }

  _left(bus, now, route, one) {
    const minutes = Math.max(0, Math.floor((now - new Date(bus.time)) / MINUTE));
    return el("li", "bus left",
      el("span", "clock", clock(new Date(bus.time), this._hass)),
      el("span", "wait", minutes < 1 ? "just left" : `${duration(minutes)} ago`),
      el("span", "status", bus.status === "live" ? lateness(bus) : "scheduled"),
      this._where(bus, route, one));
  }

  _next(bus, now, route, one, first) {
    const minutes = Math.max(0, Math.floor((new Date(bus.time) - now) / MINUTE));
    const canceled = bus.status === "canceled";
    const late = lateness(bus);
    const status = canceled ? "canceled" : bus.status === "live" ? (late || "live") : "scheduled";
    return el("li", `bus${first ? " first" : ""}${canceled ? " canceled" : ""}`,
      el("span", "clock", clock(new Date(bus.time), this._hass)),
      el("span", "wait", canceled ? "" : minutes < 1 ? "now" : duration(minutes)),
      el("span", `status${bus.status === "live" ? " live" : ""}`, status),
      this._where(bus, route, one));
  }

  _alert(alert) {
    const link = /^https?:\/\//i.test(alert.url) ? el("a", "", "More information") : null;
    if (link) Object.assign(link, { href: alert.url, target: "_blank", rel: "noopener noreferrer" });
    if (!alert.description && !link) {
      return el("div", "alert", el("span", "mark", "⚠ "), alert.title);
    }
    const summary = el("summary", "", alert.title);
    const box = el("details", "alert", summary, alert.description ? el("p", "", alert.description) : null, link ? el("p", "", link) : null);
    box.dataset.title = alert.title;
    summary.dataset.focus = `alert ${alert.title}`;
    return box;
  }
}

/* ---------- Next bus: one line per stop ---------- */

class NextCard extends BaseCard {
  getCardSize() { return 2; }
  static getConfigForm() { return this.form(); }
  _content(ids) { return this._rows(ids); }
}

/* ---------- Map: live buses and stops ---------- */

class MapCard extends BaseCard {
  getCardSize() { return 8; }

  static getConfigForm() {
    return this.form(
      { name: "show_next", default: true, selector: { boolean: {} } },
      { name: "height", selector: { number: { min: 150, max: 1000, step: 10, mode: "box", unit_of_measurement: "px" } } },
    );
  }

  set hass(hass) {
    super.hass = hass;
    if (this._map) this._map.hass = hass;
  }

  _buses() {
    const states = this._hass.states;
    // A stop's card counts the buses that go there; the map itself shows them all.
    const stops = new Set(stopIds(this._hass, this._config).map((id) => states[id]?.attributes.stop));
    return Object.values(states).filter((state) => state.entity_id.startsWith("geo_location.")
      && state.attributes.source === PLATFORM && stops.has(state.attributes.stop));
  }

  _watch() { return this._buses(); }

  _target(card) {
    if (!this._box) {
      this._box = el("div", "map");
      this._below = el("div");
      card.append(this._box, this._below);
    }
    this._box.style.height = this._config.height ? `${this._config.height}px` : "";
    return this._below;
  }

  _content(ids) {
    this._load(ids);
    const buses = this._buses();
    const coming = buses.filter((state) => !state.attributes.passed).length;
    // A bus with a live time isn't on the map until its trip starts.
    const text = !buses.length ? "No buses on the map right now."
      : !coming ? "The buses on the map have passed your stop."
        : coming === 1 ? "1 bus on the way" : `${coming} buses on the way`;
    return [el("div", "on-map", text), ...(this._config.show_next === false ? [] : this._rows(ids))];
  }

  /** Put Home Assistant's own map in the card, so it follows its theme and settings. */
  async _load(ids) {
    const wanted = JSON.stringify(ids);
    if (this._mapFor === wanted) return;
    this._mapFor = wanted;
    try {
      const helpers = await window.loadCardHelpers();
      if (this._mapFor !== wanted) return;
      const map = helpers.createCardElement({
        type: "map",
        entities: ids.map((entity) => ({ entity, label_mode: "icon" })),
        geo_location_sources: [PLATFORM],
        auto_fit: true,
        cluster: false,
      });
      map.hass = this._hass;
      // It fills the space it's given, without a border of its own.
      map.layout = "grid";
      map.style.setProperty("--ha-card-border-width", "0");
      map.style.setProperty("--ha-card-border-radius", "0");
      map.style.setProperty("--ha-card-box-shadow", "none");
      this._map = map;
      this._box.replaceChildren(map);
    } catch (error) {
      this._mapFor = undefined;
      this._box.replaceChildren(el("div", "note first-note", "The map couldn't be loaded."));
      console.error("AC Transit map:", error);
    }
  }
}

/* ---------- Card picker ---------- */

const CARDS = [
  ["ac-transit-card", StopCard, "AC Transit: Stop", "The previous 2 and next 5 buses, with service alerts."],
  ["ac-transit-next-card", NextCard, "AC Transit: Next bus", "One line per stop: when the next bus leaves."],
  ["ac-transit-map-card", MapCard, "AC Transit: Map", "Live buses on a map, with your stops."],
];

window.customCards = window.customCards || [];
for (const [type, card, name, description] of CARDS) {
  // After an update an open page can load a second version; the first one stays.
  if (customElements.get(type)) continue;
  customElements.define(type, card);
  window.customCards.push({
    type, name, description, preview: true, documentationURL: DOCS,
    getEntitySuggestion: (hass, entityId) => {
      const entity = hass.entities?.[entityId];
      return entity?.platform === PLATFORM && entity.translation_key === "next_bus"
        ? { config: { type: `custom:${type}`, entity: entityId } } : null;
    },
  });
}
