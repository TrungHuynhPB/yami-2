export const MENU_MARGIN = 8;

export type MenuPoint = {
	anchorX: number;
	anchorY: number;
	x: number;
	y: number;
};

export function fitAnchor(
	anchorX: number,
	anchorY: number,
	width: number,
	height: number,
	viewportWidth = window.innerWidth,
	viewportHeight = window.innerHeight,
	margin = MENU_MARGIN
): { x: number; y: number } {
	const maxX = Math.max(margin, viewportWidth - width - margin);
	const maxY = Math.max(margin, viewportHeight - height - margin);
	let x = anchorX;
	let y = anchorY;
	if (anchorX + width > viewportWidth - margin) {
		const left = anchorX - width;
		x = left >= margin ? left : maxX;
	}
	if (anchorY + height > viewportHeight - margin) {
		const above = anchorY - height;
		y = above >= margin ? above : maxY;
	}
	return {
		x: Math.min(Math.max(margin, x), maxX),
		y: Math.min(Math.max(margin, y), maxY)
	};
}

export function placeAtCursor(event: MouseEvent, width: number, height: number): MenuPoint {
	const anchorX = event.clientX;
	const anchorY = event.clientY;
	return { anchorX, anchorY, ...fitAnchor(anchorX, anchorY, width, height) };
}

/** Measure the open menu and move it so the click stays the anchor. Null means it already fits. */
export function readMenuFit(node: HTMLElement | null, menu: MenuPoint | null): { x: number; y: number } | null {
	if (!node || !menu) return null;
	const rect = node.getBoundingClientRect();
	if (rect.width < 1 || rect.height < 1) return null;
	const fitted = fitAnchor(menu.anchorX, menu.anchorY, rect.width, rect.height);
	if (Math.abs(fitted.x - menu.x) < 1 && Math.abs(fitted.y - menu.y) < 1) return null;
	return fitted;
}

const FLYOUT_WIDTH = 256;
const FLYOUT_MAX = 320;

/** Pin a flyout panel inside the viewport, opening left or upward when that side has more room. */
export function positionFlyout(event: Event) {
	const flyout = event.currentTarget;
	if (!(flyout instanceof HTMLElement)) return;
	const panel = flyout.querySelector(':scope > .menu-panel');
	if (!(panel instanceof HTMLElement)) return;

	const trigger = flyout.getBoundingClientRect();
	const margin = MENU_MARGIN;
	const overlap = 6;
	const spaceRight = window.innerWidth - trigger.right;
	const spaceLeft = trigger.left;
	const openLeft = spaceRight < FLYOUT_WIDTH + margin && spaceLeft > spaceRight;
	let left = openLeft ? trigger.left - FLYOUT_WIDTH + overlap : trigger.right - overlap;
	left = Math.max(margin, Math.min(left, window.innerWidth - FLYOUT_WIDTH - margin));

	const spaceBelow = window.innerHeight - trigger.top - margin;
	const spaceAbove = trigger.bottom - margin;
	const openUp = spaceBelow < FLYOUT_MAX && spaceAbove > spaceBelow;
	const room = Math.min(FLYOUT_MAX, Math.max(0, openUp ? spaceAbove : spaceBelow));

	const hidden = getComputedStyle(panel).display === 'none';
	if (hidden) panel.style.display = 'flex';
	const filter = panel.querySelector(':scope > .pixel-field');
	let chrome = 0;
	if (filter instanceof HTMLElement) {
		const style = getComputedStyle(filter);
		const marginTop = Number.parseFloat(style.marginTop);
		const marginBottom = Number.parseFloat(style.marginBottom);
		chrome =
			filter.offsetHeight +
			(Number.isFinite(marginTop) ? marginTop : 0) +
			(Number.isFinite(marginBottom) ? marginBottom : 0);
		if (chrome < 1) chrome = 56;
	}
	const border = panel.offsetHeight - panel.clientHeight;
	if (hidden) panel.style.display = '';

	const list = panel.querySelector(':scope > .menu-panel-list');
	if (list instanceof HTMLElement) {
		list.style.maxHeight = `${Math.max(0, room - chrome - border)}px`;
	}

	panel.style.position = 'fixed';
	panel.style.left = `${left}px`;
	panel.style.right = 'auto';
	panel.style.width = `${FLYOUT_WIDTH}px`;
	panel.style.maxHeight = `${room}px`;
	if (openUp) {
		panel.style.top = 'auto';
		panel.style.bottom = `${Math.max(margin, window.innerHeight - trigger.bottom)}px`;
	} else {
		panel.style.bottom = 'auto';
		panel.style.top = `${Math.max(margin, trigger.top)}px`;
	}
}
