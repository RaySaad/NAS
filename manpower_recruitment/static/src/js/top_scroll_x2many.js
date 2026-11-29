/** @odoo-module **/
import { useEffect, useRef, xml } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { X2ManyField, x2ManyField } from "@web/views/fields/x2many/x2many_field";

export class TopScrollX2Many extends X2ManyField {
    static template = xml`<div class="o_manpower_top_scroll_table" t-ref="scrollRoot">
        <div class="o_manpower_top_scroll" t-ref="topScroll" tabindex="0" aria-label="Horizontal table scroll">
            <div t-ref="scrollSpacer"/>
        </div>
        <t t-call="web.X2ManyField"/>
    </div>`;
    setup() {
        super.setup();
        const root = useRef("scrollRoot");
        const top = useRef("topScroll");
        const spacer = useRef("scrollSpacer");
        useEffect(() => {
            const viewport = root.el.querySelector(".o_list_renderer");
            const table = viewport?.querySelector("table");
            if (!viewport || !table) return;
            const syncTop = () => { if (top.el.scrollLeft !== viewport.scrollLeft) top.el.scrollLeft = viewport.scrollLeft; };
            const syncTable = () => { if (viewport.scrollLeft !== top.el.scrollLeft) viewport.scrollLeft = top.el.scrollLeft; };
            const resize = () => {
                top.el.style.direction = getComputedStyle(viewport).direction;
                top.el.style.width = `${viewport.clientWidth}px`;
                spacer.el.style.width = `${viewport.scrollWidth}px`;
                top.el.hidden = viewport.scrollWidth <= viewport.clientWidth + 1;
                syncTop();
            };
            const observer = new ResizeObserver(resize);
            observer.observe(viewport);
            observer.observe(table);
            viewport.addEventListener("scroll", syncTop, { passive: true });
            top.el.addEventListener("scroll", syncTable, { passive: true });
            resize();
            return () => {
                observer.disconnect();
                viewport.removeEventListener("scroll", syncTop);
                top.el?.removeEventListener("scroll", syncTable);
            };
        });
    }
}
registry.category("fields").add("manpower_top_scroll", { ...x2ManyField, component: TopScrollX2Many });
