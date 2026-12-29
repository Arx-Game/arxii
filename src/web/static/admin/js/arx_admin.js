// Arx II Admin - Collapsible Group Functionality

// Shared utility function to get CSRF token from cookies
function getCookie(name) {
    const value = `; ${document.cookie}`;
    const parts = value.split(`; ${name}=`);
    if (parts.length === 2) return parts.pop().split(';').shift();
    return '';
}

(function() {
    'use strict';

    const STORAGE_KEY = 'arxAdminCollapsedGroups';

    // Load collapsed state from localStorage
    function loadCollapsedState() {
        try {
            const stored = localStorage.getItem(STORAGE_KEY);
            return stored ? JSON.parse(stored) : {};
        } catch (e) {
            return {};
        }
    }

    // Save collapsed state to localStorage
    function saveCollapsedState(state) {
        try {
            localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
        } catch (e) {
            // Silently fail if localStorage is not available
        }
    }

    // Toggle group collapse state
    function toggleGroup(groupElement, save = true) {
        const isCollapsed = groupElement.classList.contains('collapsed');
        const content = groupElement.querySelector('.app-group-content');
        const header = groupElement.querySelector('.app-group-header');

        if (!content || !header) {
            return; // Safety check
        }

        if (isCollapsed) {
            // Expand
            groupElement.classList.remove('collapsed');
            header.setAttribute('aria-expanded', 'true');
            // Set max-height to scrollHeight for smooth animation
            try {
                content.style.maxHeight = content.scrollHeight + 'px';
            } catch (e) {
                content.style.maxHeight = 'none';
            }
        } else {
            // Collapse
            try {
                content.style.maxHeight = content.scrollHeight + 'px';
            } catch (e) {
                content.style.maxHeight = '0';
            }
            // Force reflow
            content.offsetHeight;
            groupElement.classList.add('collapsed');
            header.setAttribute('aria-expanded', 'false');
        }

        if (save) {
            const groupName = groupElement.dataset.group;
            const collapsedState = loadCollapsedState();
            collapsedState[groupName] = !isCollapsed;
            saveCollapsedState(collapsedState);
        }
    }

    // Initialize collapsible groups
    function initCollapsibleGroups() {
        const groups = document.querySelectorAll('.app-group');
        const collapsedState = loadCollapsedState();

        groups.forEach(group => {
            const header = group.querySelector('.app-group-header');
            const content = group.querySelector('.app-group-content');
            const groupName = group.dataset.group;

            if (!header || !content) {
                return; // Safety check
            }

            // Restore saved state
            if (collapsedState[groupName]) {
                group.classList.add('collapsed');
                header.setAttribute('aria-expanded', 'false');
            } else {
                // Set initial max-height for transitions (only for expanded groups)
                try {
                    content.style.maxHeight = content.scrollHeight + 'px';
                } catch (e) {
                    content.style.maxHeight = 'none';
                }
                header.setAttribute('aria-expanded', 'true');
            }

            // Add click handler
            header.addEventListener('click', function() {
                toggleGroup(group);
            });

            // Recalculate max-height on window resize
            let resizeTimeout;
            window.addEventListener('resize', function() {
                clearTimeout(resizeTimeout);
                resizeTimeout = setTimeout(function() {
                    if (!group.classList.contains('collapsed')) {
                        content.style.maxHeight = content.scrollHeight + 'px';
                    }
                }, 250);
            });
        });
    }

    // Initialize when DOM is ready
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initCollapsibleGroups);
    } else {
        initCollapsibleGroups();
    }
})();

// Pin button functionality
document.addEventListener('DOMContentLoaded', function() {
    const pinBtn = document.getElementById('pin-model-btn');
    if (!pinBtn) return;

    const appLabel = pinBtn.dataset.appLabel;
    const modelName = pinBtn.dataset.modelName;

    // Check current pin status
    fetch(`/admin/_pinned/?app_label=${appLabel}&model_name=${modelName}`)
        .then(r => {
            if (!r.ok) throw new Error('Failed to check pin status');
            return r.json();
        })
        .then(data => {
            updatePinButton(data.pinned);
        })
        .catch(err => {
            console.error('Pin status check failed:', err);
        });

    pinBtn.addEventListener('click', function() {
        if (pinBtn.disabled) return;
        pinBtn.disabled = true;

        const formData = new FormData();
        formData.append('app_label', appLabel);
        formData.append('model_name', modelName);

        fetch('/admin/_pin/', {
            method: 'POST',
            body: formData,
            headers: {
                'X-CSRFToken': document.querySelector('[name=csrfmiddlewaretoken]')?.value
                    || getCookie('csrftoken') || '',
            },
        })
            .then(r => {
                if (!r.ok) throw new Error('Failed to toggle pin');
                return r.json();
            })
            .then(data => {
                updatePinButton(data.pinned);
            })
            .catch(err => {
                console.error('Pin toggle failed:', err);
            })
            .finally(() => {
                pinBtn.disabled = false;
            });
    });

    function updatePinButton(pinned) {
        const textEl = pinBtn.querySelector('.pin-text');
        pinBtn.setAttribute('aria-pressed', pinned ? 'true' : 'false');
        if (pinned) {
            pinBtn.classList.add('pinned');
            textEl.textContent = 'Unpin';
        } else {
            pinBtn.classList.remove('pinned');
            textEl.textContent = 'Pin';
        }
    }
});

// Export checkbox functionality
document.addEventListener('DOMContentLoaded', function() {
    const checkboxes = document.querySelectorAll('.export-checkbox');

    checkboxes.forEach(function(checkbox) {
        checkbox.addEventListener('change', function() {
            const appLabel = checkbox.dataset.appLabel;
            const modelName = checkbox.dataset.modelName;

            checkbox.disabled = true;

            const formData = new FormData();
            formData.append('app_label', appLabel);
            formData.append('model_name', modelName);

            fetch('/admin/_exclude/', {
                method: 'POST',
                body: formData,
                headers: {
                    'X-CSRFToken': getCookie('csrftoken') || '',
                },
            })
                .then(r => {
                    if (!r.ok) throw new Error('Failed to toggle exclusion');
                    return r.json();
                })
                .then(data => {
                    // Checkbox state should be opposite of excluded
                    checkbox.checked = !data.excluded;
                })
                .catch(err => {
                    console.error('Exclusion toggle failed:', err);
                    // Revert checkbox on error
                    checkbox.checked = !checkbox.checked;
                })
                .finally(() => {
                    checkbox.disabled = false;
                });
        });
    });
});

// The short page list (#5600). The front page and the sidebar hide the pages not in
// use; typing in a search box searches every page.
document.addEventListener('DOMContentLoaded', function() {
    'use strict';

    // What a search compares (#6063): letters and digits only, in lower case, so
    // "formtrait", "form trait" and "FormTrait" are one text. A page is found by its
    // title or by its model's code name (data-model on the row's name cell), which is
    // what an error message or an agent calls it.
    const squash = function(text) {
        return text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');
    };
    const searchTexts = function(cell) {
        return cell ? [squash(cell.textContent), squash(cell.dataset.model || '')] : [];
    };
    const holds = function(texts, wanted) {
        return wanted !== '' && texts.some(function(text) { return text.includes(wanted); });
    };

    // Front page: its own search box, over the rows of every group. While it holds
    // text, the matches are one list right under it (#5623) and the groups are hidden,
    // so the matches are all there is to read (#6063).
    const pageSearch = document.getElementById('page-search');
    const pageList = document.getElementById('page-list');
    const pageTools = document.getElementById('page-list-tools');
    if (pageSearch && pageList && pageTools) {
        const pages = Array.from(pageList.querySelectorAll('tr.page-row')).map(function(row) {
            const name = row.querySelector('th');
            const link = name ? name.querySelector('a') : null;
            const block = row.closest('.module');
            const caption = block ? block.querySelector('caption') : null;
            const group = row.closest('.app-group');
            return {
                row: row,
                name: name ? name.textContent.trim().toLowerCase() : '',
                texts: searchTexts(name),
                // A pinned page is drawn twice, in the pinned block and in its own.
                key: link ? link.getAttribute('href') : null,
                block: caption ? caption.textContent.trim() : '',
                pinned: group !== null && group.dataset.group === 'recent',
            };
        });
        // Its own block is the one a pinned page is listed under.
        pages.sort(function(a, b) { return Number(a.pinned) - Number(b.pinned); });

        const matches = document.createElement('div');
        matches.id = 'page-matches';
        matches.className = 'module';
        matches.hidden = true;
        const table = document.createElement('table');
        const caption = document.createElement('caption');
        caption.textContent = 'Matches';
        const body = document.createElement('tbody');
        table.append(caption, body);
        matches.append(table);
        pageTools.after(matches);

        const matchRow = function(page) {
            const copy = page.row.cloneNode(true);
            const exportCell = copy.querySelector('.export-checkbox-cell');
            if (exportCell) {
                exportCell.remove();
            }
            const where = document.createElement('td');
            where.className = 'page-match-block';
            where.textContent = page.block;
            copy.append(where);
            return copy;
        };
        const search = function() {
            const searching = pageSearch.value.trim() !== '';
            matches.hidden = !searching;
            pageTools.parentElement.classList.toggle('page-searching', searching);
            body.replaceChildren();
            if (!searching) {
                return;
            }
            const wanted = squash(pageSearch.value);
            const seen = new Set();
            const found = pages.filter(function(page) {
                if (!holds(page.texts, wanted) || (page.key !== null && seen.has(page.key))) {
                    return false;
                }
                seen.add(page.key);
                return true;
            });
            // A name that starts with the text comes before one that only holds it,
            // and a shorter name, the closer match, before a longer one.
            const startsWith = function(page) {
                return page.texts.some(function(text) { return text.startsWith(wanted); });
            };
            found.sort(function(a, b) {
                return Number(!startsWith(a)) - Number(!startsWith(b))
                    || a.name.length - b.name.length
                    || a.name.localeCompare(b.name);
            });
            found.forEach(function(page) { body.append(matchRow(page)); });
            if (!found.length) {
                const none = document.createElement('tr');
                const cell = document.createElement('td');
                cell.className = 'page-match-none';
                cell.textContent = 'No page has that in its name.';
                none.append(cell);
                body.append(none);
            }
        };
        pageSearch.addEventListener('input', search);
        search();
    }

    // Sidebar: while Django's filter box holds text, the short list steps aside so a
    // match among the hidden pages shows. Django's own script (nav_sidebar.js) compares
    // the title as typed and hides each row that fails with an inline style. This runs
    // after it on every event, being added later, and decides again by the rule above:
    // it clears those styles and marks the matches, and arx_admin.css hides the rest,
    // with every block left empty (#6063).
    const navFilter = document.getElementById('nav-filter');
    const navSidebar = document.getElementById('nav-sidebar');
    if (navFilter && navSidebar) {
        const rows = Array.from(navSidebar.querySelectorAll('tr.page-row')).map(function(row) {
            return { row: row, texts: searchTexts(row.querySelector('th')) };
        });
        const sync = function() {
            // Not trimmed: Django's filter treats a lone space as text to match.
            const filtering = navFilter.value !== '';
            navSidebar.classList.toggle('only-in-use', !filtering);
            navSidebar.classList.toggle('filtering', filtering);
            if (!filtering) {
                return;
            }
            const wanted = squash(navFilter.value);
            let any = false;
            rows.forEach(function(page) {
                const match = holds(page.texts, wanted);
                page.row.style.display = '';
                page.row.classList.toggle('page-match', match);
                any = any || match;
            });
            navFilter.classList.toggle('no-results', !any);
        };
        navFilter.addEventListener('input', sync);
        navFilter.addEventListener('change', sync);
        navFilter.addEventListener('keyup', sync);
        sync();
    }
});

// Change forms (#5622): table columns folded behind a button, and boxes that show
// only for the category they belong to.
document.addEventListener('DOMContentLoaded', function() {
    'use strict';

    // A table with folded columns (admin/edit_inline/tabular_folded.html). The style
    // rules that hide the columns come with the table; this only opens and closes it.
    document.querySelectorAll('.folded-columns').forEach(function(wrapper) {
        const button = wrapper.querySelector('.folded-columns-toggle');
        const table = wrapper.querySelector('table');
        if (!button || !table) {
            return;
        }
        table.before(button);
        button.addEventListener('click', function() {
            const open = wrapper.classList.toggle('columns-open');
            button.textContent = open ? button.dataset.hide : button.dataset.show;
            button.setAttribute('aria-expanded', open ? 'true' : 'false');
        });
    });

    // A select that decides which boxes apply (the category on a modifier target). Its
    // data-boxes-shown-for maps a box's name to the values of the select it belongs to.
    // A box also shows while it holds a value or an error, and one link shows them all.
    document.querySelectorAll('select[data-boxes-shown-for]').forEach(function(select) {
        const shownFor = JSON.parse(select.dataset.boxesShownFor);
        const boxes = Object.keys(shownFor).map(function(name) {
            return { name: name, row: document.querySelector('.form-row.field-' + name) };
        }).filter(function(box) { return box.row; });
        if (!boxes.length) {
            return;
        }
        const filled = function(row) {
            return Array.from(row.querySelectorAll('input, select, textarea')).some(function(el) {
                if (el.type === 'checkbox') {
                    return el.checked;
                }
                return el.type !== 'hidden' && el.value !== '';
            });
        };
        const link = document.createElement('a');
        link.href = '#';
        const holder = document.createElement('div');
        holder.className = 'form-row other-boxes';
        holder.append(link);
        boxes[boxes.length - 1].row.after(holder);

        let showAll = false;
        const apply = function() {
            let notForThis = 0;
            boxes.forEach(function(box) {
                const applies = shownFor[box.name].includes(select.value)
                    || filled(box.row)
                    || box.row.querySelector('.errorlist') !== null;
                if (!applies) {
                    notForThis += 1;
                }
                box.row.classList.toggle('box-not-for-category', !applies && !showAll);
            });
            holder.hidden = notForThis === 0;
            link.textContent = showAll ? select.dataset.boxesHide : select.dataset.boxesShow;
        };
        link.addEventListener('click', function(event) {
            event.preventDefault();
            showAll = !showAll;
            apply();
        });
        select.addEventListener('change', apply);
        apply();
    });
});
