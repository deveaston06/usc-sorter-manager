frappe.pages["usc-dashboard"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: "USC Sorter Manager",
		single_column: true,
	});

	page.add_inner_button("Go to Hosts", () => frappe.set_route("List", "USC Sorter Host"));
	page.add_inner_button("Go to Containers", () => frappe.set_route("List", "USC Container"));
	page.add_inner_button("Refresh", () => refresh());

	const workflow_steps = [
{
			num: "01",
			title: "Connect ThingsBoard & Settings",
			badge: "Auth Setup",
			body: "Create an API Key in ThingsBoard User Details and paste it into <b>USC Sorter Settings</b>. Also add the 3 server credentials from USC Sorter Settings into your ThingsBoard Customer Server Attributes.",
			route: ["Form", "USC Sorter Settings"],
			btn_label: "Open Settings",
			btn_icon: "fa fa-cog",
		},
		{
			num: "02",
			title: "Claim Host & Assign Warehouse",
			badge: "Hardware",
			body: "Claim the physical <b>USC Sorter Host</b> by secret code and assign its <b>Warehouse</b> so Light-to-Pick operations match Stock Entry Source and Target warehouses.",
			route: ["device-claim"],
			btn_label: "Claim Device",
			btn_icon: "fa fa-laptop",
		},
		{
			num: "03",
			title: "Associate Containers with Items",
			badge: "Mapping",
			body: "Select active Items, click <b>USC Sorter → Associate Containers</b>, and link them to container UDIDs so the sorter knows which bin holds each SKU.",
			route: ["List", "Item", {"disabled": "0"}],
			btn_label: "Go to Item List",
			btn_icon: "fa fa-cube",
		},
		{
			num: "04",
			title: "Trigger Pick / Place on Draft Entries",
			badge: "Live Ops",
			body: "While a Stock Entry is in <b>Draft</b> mode, click <b>USC Sorter → Pick</b> or <b>Place</b> to fire LED Light-to-Pick guidance on the host rack.",
			route: ["List", "Stock Entry", {"docstatus": "0"}],
			btn_label: "Open Stock Entries",
			btn_icon: "fa fa-exchange",
		},
		{
			num: "05",
			title: "Auto-Reconcile & Auto-Submit",
			badge: "Completion",
			body: "The operator executes the pick/place sequence on the rack. Confirmed items submit automatically (and unconfirmed remainder rows split into a separate draft).",
			route: null,
			btn_label: "Ready to Operate",
			btn_icon: "fa fa-check-circle",
		},
	];

	const steps_html = workflow_steps
		.map(
			(s) => `
			<div class="usc-step-card">
				<div class="usc-step-head">
					<span class="usc-step-num">${s.num}</span>
					<span class="usc-step-badge">${__(s.badge)}</span>
				</div>
				<div class="usc-step-title">${__(s.title)}</div>
				<div class="usc-step-body">${__(s.body)}</div>
				<div class="usc-step-footer">
					${
						s.route
							? `<button class="btn btn-xs btn-primary usc-step-btn" data-step-num="${s.num}">
									<i class="${s.btn_icon}" style="margin-right: 5px;"></i> ${__(s.btn_label)}
								</button>`
							: `<span class="usc-step-done"><i class="fa fa-check text-success"></i> ${__(s.btn_label)}</span>`
					}
				</div>
			</div>
		`
		)
			.join("");

	const $body = $(`
		<style>
			.usc-dash {
				padding: 18px;
				background: linear-gradient(180deg, var(--bg-color) 0%, var(--subtle-fg) 100%);
				min-height: calc(100vh - 120px);
			}
			.usc-hero {
				display: flex;
				flex-wrap: wrap;
				justify-content: space-between;
				align-items: center;
				gap: 12px;
				padding: 18px 22px;
				border-radius: 12px;
				background: linear-gradient(135deg, #0f172a 0%, #1e3a5f 60%, #0f766e 100%);
				color: #f8fafc;
				margin-bottom: 18px;
				box-shadow: 0 8px 24px rgba(15, 23, 42, 0.12);
			}
			.usc-mascot-img {
				width: 68px;
				height: 68px;
				object-fit: contain;
				border-radius: 50%;
				background: rgba(255, 255, 255, 0.15);
				border: 2px solid rgba(255, 255, 255, 0.3);
				padding: 4px;
				box-shadow: 0 4px 12px rgba(0,0,0,0.2);
			}
			.usc-hero h4 {
				margin: 0 0 4px;
				color: #fff;
				font-weight: 700;
			}
			.usc-hero p {
				margin: 0;
				color: rgba(248, 250, 252, 0.85);
				font-size: 13px;
			}
			.usc-hero-meta {
				font-size: 12px;
				padding: 6px 12px;
				border-radius: 999px;
				background: rgba(255, 255, 255, 0.14);
				border: 1px solid rgba(255, 255, 255, 0.22);
				white-space: nowrap;
			}
			.usc-kpi-card {
				padding: 16px 18px;
				border-radius: 12px;
				background: var(--card-bg);
				border: 1px solid var(--border-color);
				box-shadow: var(--shadow-sm);
				height: 100%;
			}
			.usc-kpi-top {
				display: flex;
				justify-content: space-between;
				align-items: center;
				margin-bottom: 8px;
			}
			.usc-kpi-value {
				font-size: 26px;
				font-weight: 700;
				line-height: 1.1;
				color: var(--heading-color);
			}
			.usc-kpi-label {
				font-size: 13px;
				color: var(--text-muted);
				margin-top: 4px;
			}
			.usc-kpi-pct {
				font-size: 12px;
				font-weight: 600;
				padding: 3px 9px;
				border-radius: 999px;
				background: var(--control-bg);
				color: var(--text-color);
			}
			.usc-progress {
				height: 7px;
				border-radius: 999px;
				background: var(--control-bg);
				overflow: hidden;
				margin-top: 12px;
			}
			.usc-progress > div {
				height: 100%;
				border-radius: 999px;
				transition: width 0.35s ease;
			}
			.usc-panel {
				background: var(--card-bg);
				border: 1px solid var(--border-color);
				border-radius: 12px;
				padding: 16px 18px;
				box-shadow: var(--shadow-sm);
				height: 100%;
			}
			.usc-panel-title {
				display: flex;
				justify-content: space-between;
				align-items: center;
				margin-bottom: 12px;
				font-weight: 600;
				font-size: 14px;
			}
			.usc-row {
				display: flex;
				justify-content: space-between;
				align-items: center;
				gap: 10px;
				padding: 9px 10px;
				border-radius: 8px;
				cursor: pointer;
				border-bottom: 1px solid var(--subtle-border-color);
				transition: background 0.15s ease;
			}
			.usc-row:last-child {
				border-bottom: none;
			}
			.usc-row:hover {
				background: var(--subtle-fg);
			}
			.usc-pill {
				font-size: 11px;
				font-weight: 600;
				padding: 2px 8px;
				border-radius: 999px;
				white-space: nowrap;
			}
			.usc-pill-online { background: #dcfce7; color: #166534; }
			.usc-pill-offline { background: #fee2e2; color: #991b1b; }
			.usc-pill-muted { background: var(--control-bg); color: var(--text-muted); }
			.usc-pill-accent { background: #e0f2fe; color: #075985; }
			.usc-guide-wrap {
				margin-top: 20px;
				background: var(--card-bg);
				border: 1px solid var(--border-color);
				border-radius: 12px;
				padding: 18px;
				box-shadow: var(--shadow-sm);
			}
			.usc-steps-grid {
				display: grid;
				grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
				gap: 12px;
				margin-top: 12px;
			}
			.usc-step-card {
				display: flex;
				flex-direction: column;
				border: 1px solid var(--border-color);
				border-radius: 10px;
				padding: 14px;
				background: var(--subtle-fg);
			}
			.usc-step-head {
				display: flex;
				justify-content: space-between;
				align-items: center;
				margin-bottom: 8px;
			}
			.usc-step-num {
				font-weight: 700;
				font-size: 12px;
				color: #0f766e;
				letter-spacing: 0.04em;
			}
			.usc-step-badge {
				font-size: 10px;
				font-weight: 600;
				padding: 2px 7px;
				border-radius: 999px;
				background: var(--card-bg);
				border: 1px solid var(--border-color);
				color: var(--text-muted);
			}
			.usc-step-title {
				font-weight: 600;
				font-size: 13px;
				margin-bottom: 6px;
				color: var(--heading-color);
			}
			.usc-step-body {
				font-size: 12px;
				line-height: 1.5;
				color: var(--text-muted);
				flex: 1;
			}
			.usc-step-footer {
				margin-top: 12px;
				padding-top: 10px;
				border-top: 1px solid var(--subtle-border-color);
				display: flex;
				align-items: center;
			}
			.usc-step-done {
				font-size: 12px;
				font-weight: 600;
				color: var(--text-muted);
			}
		</style>
		<div class="usc-dash">
			<div class="usc-hero">
				<div class="usc-hero-content">
					<img
						class="usc-mascot-img"
						src="/assets/usc_sorter_manager/usc-logo.png"
						alt="${__("USC Sorter Mascot")}"
						onerror="this.style.display='none';"
					/>
					<div>
						<h4>${__("USC Sorter Control Center")}</h4>
						<p>${__("Live host readiness, container-to-item association coverage, and guided Stock Entry dispatch.")}</p>
					</div>
				</div>
				<div class="usc-hero-meta" id="usc-last-sync">${__("Syncing...")}</div>
			</div>

			<div class="row" style="row-gap:14px;margin-bottom:18px;">
				<div class="col-sm-6"><div id="usc-host-summary"></div></div>
				<div class="col-sm-6"><div id="usc-container-summary"></div></div>
			</div>

			<div class="row" style="row-gap:14px;">
				<div class="col-sm-6">
					<div class="usc-panel">
						<div class="usc-panel-title">
							<span>${__("Recent Hosts")}</span>
							<span class="text-muted" style="font-size:12px;">${__("Click to open")}</span>
						</div>
						<div id="usc-host-list"></div>
					</div>
				</div>
				<div class="col-sm-6">
					<div class="usc-panel">
						<div class="usc-panel-title">
							<span>${__("Recent Containers")}</span>
							<span class="text-muted" style="font-size:12px;">${__("Click to open")}</span>
						</div>
						<div id="usc-container-list"></div>
					</div>
				</div>
			</div>

			<div class="usc-guide-wrap">
				<div class="usc-panel-title" style="margin-bottom:4px;">
					<span>${__("How It Works — 5 Setup & Execution Steps")}</span>
					<span class="text-muted" style="font-size:12px;">${__("Ordered for first-time setup")}</span>
				</div>
				<div class="text-muted" style="font-size:12px;">
					${__("Follow this sequence so ThingsBoard attributes, warehouse filters, container mappings, and automated Stock Entry submissions stay in sync.")}
				</div>
				<div class="usc-steps-grid">${steps_html}</div>
			</div>
		</div>
	`).appendTo(page.body);

	const step_by_num = Object.fromEntries(workflow_steps.map((s) => [s.num, s]));
	$body.find(".usc-step-btn").on("click", function () {
		const step = step_by_num[$(this).data("step-num")];
		if (!step || !step.route) {
			return;
		}
		frappe.set_route(...step.route);
	});

	function render_summary(el, count, total, label, bar_color) {
		const pct = total > 0 ? Math.round((count / total) * 100) : 0;
		$(el).html(`
			<div class="usc-kpi-card">
				<div class="usc-kpi-top">
					<div class="usc-kpi-value">${count} <span style="font-size:15px;font-weight:500;color:var(--text-muted);">/ ${total}</span></div>
					<span class="usc-kpi-pct">${pct}%</span>
				</div>
				<div class="usc-kpi-label">${label}</div>
				<div class="usc-progress">
					<div style="width:${pct}%;background:${bar_color};"></div>
				</div>
			</div>
		`);
	}

	function status_pill(status) {
		if (status === "Online") {
			return `<span class="usc-pill usc-pill-online">${__("Online")}</span>`;
		}
		if (status === "Offline") {
			return `<span class="usc-pill usc-pill-offline">${__("Offline")}</span>`;
		}
		return `<span class="usc-pill usc-pill-muted">${frappe.utils.escape_html(status || __("Pending"))}</span>`;
	}

	function render_rows(el, doctype, rows, route_field, mode) {
		if (!rows.length) {
			$(el).html(`<div class="text-muted" style="padding:8px 2px;">${__("None yet")}</div>`);
			return;
		}
		const html = rows
			.map((r) => {
				const right =
					mode === "host"
						? status_pill(r.status)
						: r.item_code
						? `<span class="usc-pill usc-pill-accent">${frappe.utils.escape_html(r.item_code)}</span>`
						: `<span class="usc-pill usc-pill-muted">${__("Unassociated")}</span>`;

				const sub =
					mode === "container" && r.current_host
						? `<div class="text-muted" style="font-size:11px;">${__("Host")}: ${frappe.utils.escape_html(r.current_host)}</div>`
						: "";

				return `
					<div class="usc-row" data-name="${frappe.utils.escape_html(r.name)}">
						<div>
							<b>${frappe.utils.escape_html(r.name)}</b>
							${sub}
						</div>
						<div>${right}</div>
					</div>
				`;
			})
			.join("");

		$(el).html(html);
		$(el)
			.find(".usc-row")
			.on("click", function () {
				frappe.set_route(route_field, doctype, $(this).data("name"));
			});
	}

	function render_error(el, err) {
		const msg =
			(err && (err._server_messages || err.message)) ||
			__("Could not load records (check permissions or console).");
		$(el).html(
			`<div class="text-danger" style="padding:8px 2px;font-size:12px;">${frappe.utils.escape_html(String(msg))}</div>`
		);
	}

	function refresh() {
		frappe.db
			.get_list("USC Sorter Host", {
				fields: ["name", "status", "last_seen"],
				limit: 10,
				order_by: "modified desc",
			})
			.then((hosts) => {
				const online = hosts.filter((h) => h.status === "Online").length;
				render_summary("#usc-host-summary", online, hosts.length, __("Hosts Online"), "#16a34a");
				render_rows("#usc-host-list", "USC Sorter Host", hosts, "Form", "host");
			})
			.catch((err) => {
				console.error("USC dashboard host fetch failed:", err);
				render_summary("#usc-host-summary", 0, 0, __("Hosts Online"), "#16a34a");
				render_error("#usc-host-list", err);
			});

		frappe.db
			.get_list("USC Container", {
				fields: ["name", "item_code", "current_host", "disabled"],
				limit: 10,
				order_by: "modified desc",
			})
			.then((containers) => {
				const active = containers.filter((c) => !c.disabled);
				const associated = active.filter((c) => Boolean(c.item_code)).length;
				render_summary(
					"#usc-container-summary",
					associated,
					active.length,
					__("Containers Associated"),
					"#0284c7"
				);
				render_rows("#usc-container-list", "USC Container", containers, "Form", "container");
			})
			.catch((err) => {
				console.error("USC dashboard container fetch failed:", err);
				render_summary("#usc-container-summary", 0, 0, __("Containers Associated"), "#0284c7");
				render_error("#usc-container-list", err);
			});

		$("#usc-last-sync").text(__("Updated {0}", [frappe.datetime.now_time()]));
	}

	refresh();
	const timer = setInterval(refresh, 30000);
	$(wrapper).on("remove", () => clearInterval(timer));
};