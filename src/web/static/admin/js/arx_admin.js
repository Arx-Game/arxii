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

    // One row of a page list, as a search reads it.
    const pageOf = function(row) {
        const name = row.querySelector('th');
        const link = name ? name.querySelector('a') : null;
        const block = row.closest('.module');
        const caption = block ? block.querySelector('caption') : null;
        return {
            row: row,
            name: name ? name.textContent.trim().toLowerCase() : '',
            texts: searchTexts(name),
            // A pinned page is drawn twice, in the pinned block and in its own.
            key: link ? link.getAttribute('href') : null,
            block: caption ? caption.textContent.trim() : '',
            pinned: row.closest('.app-_recent') !== null,
        };
    };
    const pagesIn = function(list) {
        const pages = Array.from(list.querySelectorAll('tr.page-row')).map(pageOf);
        // Its own block is the one a pinned page is listed under.
        return pages.sort(function(a, b) { return Number(a.pinned) - Number(b.pinned); });
    };
    // The pages that hold the text, each once, the closest first: a name that starts
    // with the text comes before one that only holds it, and a shorter name before a
    // longer one.
    const closest = function(pages, wanted) {
        const seen = new Set();
        const found = pages.filter(function(page) {
            if (!holds(page.texts, wanted) || (page.key !== null && seen.has(page.key))) {
                return false;
            }
            seen.add(page.key);
            return true;
        });
        const startsWith = function(page) {
            return page.texts.some(function(text) { return text.startsWith(wanted); });
        };
        return found.sort(function(a, b) {
            return Number(!startsWith(a)) - Number(!startsWith(b))
                || a.name.length - b.name.length
                || a.name.localeCompare(b.name);
        });
    };
    // An empty block for the list of matches.
    const matchesBlock = function(id, heading) {
        const block = document.createElement('div');
        block.id = id;
        block.className = 'module';
        block.hidden = true;
        const table = document.createElement('table');
        if (heading) {
            const caption = document.createElement('caption');
            caption.textContent = heading;
            table.append(caption);
        }
        const body = document.createElement('tbody');
        table.append(body);
        block.append(table);
        return { block: block, body: body };
    };
    const noMatch = function() {
        const none = document.createElement('tr');
        const cell = document.createElement('td');
        cell.className = 'page-match-none';
        cell.textContent = 'No page has that in its name.';
        none.append(cell);
        return none;
    };

    // Front page: its own search box, over the rows of every group. While it holds
    // text, the matches are one list right under it (#5623) and the groups are hidden,
    // so the matches are all there is to read (#6063).
    const pageSearch = document.getElementById('page-search');
    const pageList = document.getElementById('page-list');
    const pageTools = document.getElementById('page-list-tools');
    if (pageSearch && pageList && pageTools) {
        const pages = pagesIn(pageList);
        const matches = matchesBlock('page-matches', 'Matches');
        pageTools.after(matches.block);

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
            matches.block.hidden = !searching;
            pageTools.parentElement.classList.toggle('page-searching', searching);
            const found = searching ? closest(pages, squash(pageSearch.value)) : [];
            matches.body.replaceChildren(...found.map(matchRow));
            if (searching && !found.length) {
                matches.body.append(noMatch());
            }
        };
        pageSearch.addEventListener('input', search);
        search();
    }

    // Sidebar: while Django's filter box holds text, the sidebar is one list of the
    // pages that match, the closest first, and no block or heading shows (#6093): the
    // person typing is looking for a page, not for where it is filed. Every page is
    // searched, in use or not. Django's own script (nav_sidebar.js) compares the title
    // as typed and hides each row that fails with an inline style. This runs after it
    // on every event, being added later: it clears those styles, so the short list is
    // whole again once the box is empty, and decides by the rule above.
    const navFilter = document.getElementById('nav-filter');
    const navSidebar = document.getElementById('nav-sidebar');
    if (navFilter && navSidebar) {
        const pages = pagesIn(navSidebar);
        const matches = matchesBlock('nav-matches', '');
        navSidebar.append(matches.block);

        const matchRow = function(page, sameTitle) {
            const copy = page.row.cloneNode(true);
            const name = copy.querySelector('th');
            // The row it was copied from keeps the id.
            name.removeAttribute('id');
            // Two pages can share a title. Only then does a match say its block.
            if (sameTitle) {
                const where = document.createElement('span');
                where.className = 'page-match-block';
                where.textContent = page.block;
                name.append(where);
            }
            return copy;
        };
        // The text the list was last drawn for, and whether it found a page.
        let listed = null;
        let any = false;
        const list = function(wanted) {
            const found = wanted === '' ? [] : closest(pages, wanted);
            const titles = found.map(function(page) { return page.name; });
            matches.body.replaceChildren(...found.map(function(page) {
                return matchRow(page, titles.indexOf(page.name) !== titles.lastIndexOf(page.name));
            }));
            if (wanted !== '' && !found.length) {
                matches.body.append(noMatch());
            }
            listed = wanted;
            any = found.length > 0;
        };
        const sync = function() {
            // Text with no letter or digit in it, a lone space or a hyphen, narrows
            // nothing: the short list stays as it is.
            const wanted = squash(navFilter.value);
            const filtering = wanted !== '';
            // The short list's rule would hide a match that is not on it.
            navSidebar.classList.toggle('only-in-use', !filtering);
            navSidebar.classList.toggle('filtering', filtering);
            matches.block.hidden = !filtering;
            pages.forEach(function(page) { page.row.style.display = ''; });
            // The box fires "change" when a press on a match takes the focus from it.
            // Drawing the list again then would replace the link under the pointer
            // before the press ends, and the press would open nothing.
            if (wanted !== listed) {
                list(wanted);
            }
            navFilter.classList.toggle('no-results', filtering && !any);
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
