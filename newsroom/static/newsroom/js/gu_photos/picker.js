// The photo picker of the article editors, see plugin.js. In a shadow root, so
// that the css of the site and of grappelli stays out.
(function () {
    'use strict';

    if (window.GUPhotos) {
        return;
    }

    var API = '/article_photos/';
    var ROOT = 'uploads/images';
    var PHOTOGRAPHERS = ROOT + '/photographers';
    var USABLE = /\.(jpe?g|png|gif|webp)$/i;
    var CSS = document.currentScript.src.replace(/picker\.js/, 'picker.css');
    var FONTS = document.currentScript.src.replace(/js\/gu_photos\/picker\.js.*/, 'fonts/');
    var CREDIT = /\s*\b((?:(?:archive|file|all) )?photos?(?: by)?):\s*([^:]+?)\.?\s*$/i;
    var INLINE = { A: 1, EM: 1, I: 1, STRONG: 1, B: 1, SUP: 1, SUB: 1 };
    var ICONS = {
        close: 'M5 5l14 14M19 5L5 19',
        search: 'M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13zM15.5 15.5L20 20',
        folder: 'M3 6.5h6.5l2 2.5H21v10H3z',
        enlarge: 'M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5',
        crop: 'M7 2v15h15M2 7h15v15',
        turn: 'M19.5 12a7.5 7.5 0 1 1-2.6-5.7L20 9M20 4v5h-5',
        up: 'M12 19V5M6 11l6-6 6 6',
        down: 'M12 5v14M6 13l6 6 6-6',
        prev: 'M15 5l-7 7 7 7',
        next: 'M9 5l7 7-7 7',
        upload: 'M12 16V4M7 9l5-5 5 5M4 16v4h16v-4',
        bin: 'M4 7h16M9 7V4h6v3M6.5 7l1 13h9l1-13',
        swap: 'M4 8h15M15 4l4 4-4 4M20 16H5M9 12l-4 4 4 4'
    };

    function h(tag, attrs) {
        var el = document.createElement(tag);
        Object.keys(attrs || {}).forEach(function (key) {
            var value = attrs[key];
            if (key.slice(0, 2) === 'on') {
                el.addEventListener(key.slice(2), value);
            } else if (key === 'text') {
                el.textContent = value;
            } else if (value === true) {
                el.setAttribute(key, '');
            } else if (value !== false && value !== null && value !== undefined) {
                el.setAttribute(key, value);
            }
        });
        for (var i = 2; i < arguments.length; i++) {
            if (arguments[i]) {
                el.append(arguments[i]);
            }
        }
        return el;
    }

    function icon(name) {
        var span = h('span', { 'class': 'icon', 'aria-hidden': 'true' });
        span.innerHTML = '<svg viewBox="0 0 24 24"><path d="' + ICONS[name] + '"/></svg>';
        return span;
    }

    function iconButton(name, label, onclick, extra) {
        return h('button', {
            type: 'button', 'class': 'icon-button ' + (extra || ''),
            'aria-label': label, title: label, onclick: onclick
        }, icon(name));
    }

    function plural(n, word) {
        return n + ' ' + word + (n === 1 ? '' : 's');
    }

    function escapeHtml(text) {
        return h('i', { text: text }).innerHTML;
    }

    function csrf() {
        var field = document.querySelector('input[name=csrfmiddlewaretoken]');
        var cookie = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        // the field is out of date after logging in again in another tab
        return cookie ? cookie[1] : field ? field.value : '';
    }

    function explain(status, text) {
        try {
            var data = JSON.parse(text);
            if (data.error) {
                return data.error;
            }
        } catch (e) { /* not JSON, e.g. an nginx page */ }
        if (status === 413) {
            return 'This photo is too large for the server. Please make it smaller.';
        }
        if (status === 403) {
            return 'You may have been logged out. Log in again in another tab, then try again here.';
        }
        return status
            ? 'The server had an error. Please try again.'
            : 'Could not reach the server. Check your connection and try again.';
    }

    function send(method, url, data, options) {
        options = options || {};
        return new Promise(function (resolve, reject) {
            var xhr = new XMLHttpRequest();
            xhr.open(method, API + url);
            if (method === 'POST') {
                xhr.setRequestHeader('X-CSRFToken', csrf());
            }
            if (options.progress) {
                xhr.upload.onprogress = function (e) {
                    if (e.lengthComputable) {
                        options.progress(e.loaded / e.total);
                    }
                };
            }
            xhr.onload = function () {
                var type = xhr.getResponseHeader('Content-Type') || '';
                if (xhr.status === 200 && /json/.test(type)) {
                    resolve(JSON.parse(xhr.responseText));
                } else {
                    reject(new Error(explain(xhr.status, xhr.responseText)));
                }
            };
            xhr.onerror = function () { reject(new Error(explain(0, ''))); };
            xhr.send(data || null);
        });
    }

    function get(url, params) {
        return send('GET', url + '?' + new URLSearchParams(params));
    }

    function post(url, params) {
        return send('POST', url, new URLSearchParams(params));
    }

    function folderName(path) {
        return path === ROOT ? 'All folders' : path.split('/').pop();
    }

    function thumbUrl(photo) {
        return photo.path
            ? API + 'thumb/?' + new URLSearchParams({ path: photo.path }) : photo.url;
    }

    function bigUrl(photo) {
        return photo.path && !/\.svg$/i.test(photo.path)
            ? '/image/enlarged/?src=' + encodeURIComponent(photo.url) : photo.url;
    }

    // Captions are <p class="caption">What it shows. Photo: Name</p>

    function tidyInline(node) {
        Array.prototype.slice.call(node.childNodes).forEach(function (child) {
            if (child.nodeType === 3) {
                return;
            }
            if (child.nodeType !== 1) {
                child.remove();
                return;
            }
            tidyInline(child);
            if (child.tagName === 'BR') {
                child.replaceWith(' ');
            } else if (!INLINE[child.tagName] || !child.textContent.trim()) {
                child.replaceWith.apply(child, Array.prototype.slice.call(child.childNodes));
            } else {
                Array.prototype.slice.call(child.attributes).forEach(function (attr) {
                    if (!/^(href|target|rel|title|data-cke-saved-href)$/.test(attr.name)) {
                        child.removeAttribute(attr.name);
                    }
                });
            }
        });
        node.normalize();
    }

    function splitCaption(html) {
        var template = document.createElement('template');
        template.innerHTML = html || '';
        var walker = document.createTreeWalker(template.content, 4);
        var last, node;
        while ((node = walker.nextNode())) {
            if (node.data.trim()) {
                last = node;
            }
        }
        var match = last && CREDIT.exec(last.data);
        if (match) {
            last.data = last.data.slice(0, match.index);
        }
        tidyInline(template.content);
        return {
            html: template.innerHTML.replace(/^(\s|&nbsp;)+|(\s|&nbsp;)+$/g, ''),
            label: match ? match[1] : 'Photo',
            credit: match ? match[2].trim() : ''
        };
    }

    function joinCaption(html, label, credit) {
        if (!credit) {
            return html;
        }
        credit = label + ': ' + escapeHtml(credit);
        if (!html) {
            return credit;
        }
        var text = h('i');
        text.innerHTML = html;
        var ended = /[.!?\u2026:]["'\u2019\u201d)]*\s*$/.test(text.textContent);
        return html + (ended ? ' ' : '. ') + credit;
    }

    var ui;
    var session = null;
    var cards = [];
    var lib = { mode: 'latest', folder: '', q: '', page: 1, photos: [], request: 0 };
    var looking = null; // the photo in the library we're looking at
    var looked = null; // the card, if we're looking at one
    var fixing = null; // {card, tray, editor} while a photo is being changed
    var opened = null; // the card that is unfolded
    var lastPicked = null;
    var uploads = { waiting: [], running: 0 };
    var dragged = null;

    function build() {
        ui = {};
        var host = h('div', { id: 'gu-photos' });
        var shadow = host.attachShadow({ mode: 'open' });

        ui.file = h('input', {
            type: 'file', multiple: true, hidden: true,
            accept: 'image/jpeg,image/png,image/gif,image/webp',
            onchange: function () { addFiles(ui.file.files); ui.file.value = ''; }
        });
        ui.search = h('input', {
            type: 'search', placeholder: 'Search by photographer, folder or file name',
            'aria-label': 'Search photos', oninput: searchSoon
        });
        ui.latest = h('button', { type: 'button', 'class': 'tab', text: 'Latest', onclick: function () { show('latest'); } });
        ui.folders = h('button', { type: 'button', 'class': 'tab', text: 'Folders', onclick: function () { show('folder', ROOT); } });
        ui.title = h('h2', { id: 'title' });
        ui.crumbs = h('nav', { 'class': 'crumbs', 'aria-label': 'Folder' });
        ui.folderList = h('div', { 'class': 'folders' });
        ui.grid = h('div', { 'class': 'grid' });
        ui.message = h('div', { 'class': 'message', role: 'status' });
        ui.more = h('button', { type: 'button', 'class': 'button more', text: 'Show more photos', onclick: nextPage });
        ui.scroller = h('div', { 'class': 'scroller' }, ui.folderList, ui.grid, ui.message, ui.more);
        ui.uploadText = h('span');
        ui.tools = h('div', { 'class': 'tools' },
            h('div', { 'class': 'tabs' }, ui.latest, ui.folders),
            h('label', { 'class': 'search' }, icon('search'), ui.search),
            h('button', {
                type: 'button', 'class': 'button upload',
                onclick: function () { ui.file.click(); }
            }, icon('upload'), ui.uploadText));
        ui.library = h('section', { 'class': 'library', tabindex: '-1', 'aria-label': 'Photo library' }, ui.crumbs, ui.scroller);

        ui.look = h('section', { 'class': 'look', tabindex: '-1', 'aria-label': 'Large photo', hidden: true });
        ui.fix = h('section', { 'class': 'fix', tabindex: '-1', 'aria-label': 'Crop or edit photo', hidden: true });

        ui.trayTitle = h('h3');
        ui.clear = h('button', { type: 'button', 'class': 'plain', text: 'Remove all', onclick: function () {
            cards.slice().forEach(drop);
        } });
        ui.empty = h('div', { 'class': 'empty' });
        ui.empty.innerHTML = '<p>Click photos to choose them. They are inserted in the order you click.</p>' +
            '<p>You can also drag photos in from your computer.</p>';
        ui.cards = h('ol', { 'class': 'cards' });
        ui.problem = h('p', { 'class': 'problem', role: 'alert', hidden: true });
        ui.stuck = h('p', { 'class': 'problem', hidden: true });
        ui.done = h('button', { type: 'button', 'class': 'button primary', onclick: finish });
        ui.tray = h('aside', { 'class': 'tray', 'aria-label': 'Chosen photos' },
            h('div', { 'class': 'tray-head' }, ui.trayTitle, ui.clear), h('div', { 'class': 'tray-scroll' }, ui.empty, ui.cards),
            h('div', { 'class': 'foot' }, ui.problem, ui.stuck, ui.done));

        ui.swap = h('button', { type: 'button', 'class': 'swap', onclick: function () {
            ui.dialog.classList.toggle('show-tray');
            paintFoot();
        } });
        ui.ask = h('div', { 'class': 'ask', hidden: true });
        ui.dropText = h('b');
        ui.drop = h('div', { 'class': 'drop', hidden: true }, icon('upload'), ui.dropText);
        ui.dialog = h('dialog', { 'aria-labelledby': 'title' },
            ui.header = h('header', {}, ui.title, ui.tools, ui.swap, iconButton('close', 'Close', function () { unlessChanged(close); })),
            ui.body = h('div', { 'class': 'body' }, h('div', { 'class': 'stage' }, ui.library, ui.look, ui.fix), ui.tray),
            ui.ask, ui.drop, ui.file);

        ui.dialog.addEventListener('cancel', function (e) {
            if (e.target !== ui.dialog) {
                return; // the file chooser has a cancel event too
            }
            e.preventDefault();
            stepBack();
        });
        // Chrome may close it without a cancel event
        ui.dialog.addEventListener('close', function () {
            if (session && !ui.dialog.open) {
                tidyUp();
            }
        });
        // keeps the page's own shortcuts quiet
        ui.dialog.addEventListener('keydown', function (e) {
            e.stopPropagation();
            keys(e);
        });
        ['dragenter', 'dragover', 'dragleave', 'drop'].forEach(function (type) {
            ui.dialog.addEventListener(type, dragFiles);
        });
        if ('IntersectionObserver' in window) {
            new IntersectionObserver(function (seen) {
                if (seen[0].isIntersecting && !ui.more.hidden) {
                    nextPage();
                }
            }, { root: ui.scroller, rootMargin: '400px' }).observe(ui.more);
        }

        // The admin has no Inter, and fonts can't be loaded inside a shadow root
        [['regular', '400'], ['700', '700']].forEach(function (font) {
            var face = new FontFace('GU Inter', 'url(' + FONTS + 'inter-v11-latin-' + font[0] + '.woff2)', { weight: font[1] });
            document.fonts.add(face);
        });

        ui.dialog.style.visibility = 'hidden';
        var css = h('link', { rel: 'stylesheet', href: CSS });
        css.onload = css.onerror = function () { ui.dialog.style.visibility = ''; };
        ui.shadow = shadow;
        shadow.append(css, ui.dialog);
        document.body.append(host);
    }

    function open(options) {
        if (!ui) {
            build();
        }
        session = options;
        ui.dialog.classList.toggle('editing', !!session.edit);
        ui.dialog.classList.remove('show-tray');
        problem('');
        if (!ui.dialog.open) {
            ui.dialog.showModal();
        }
        document.documentElement.style.overflow = 'hidden';
    }

    function add(options) {
        open(options);
        drawCards();
        show(lib.mode, lib.folder, lib.q);
        if (options.files && options.files.length) {
            addFiles(options.files, true);
        } else {
            ui.search.focus();
        }
    }

    function edit(options) {
        options.edit = true;
        options.kept = cards;
        open(options);
        var caption = splitCaption(options.caption);
        var card = makeCard({ url: options.src, name: '', path: '' }, {
            alt: options.alt, caption: caption.html, label: caption.label, credit: caption.credit
        });
        card.unchanged = true;
        card.before = wordsOf(card);
        cards = [card];
        drawCards();
        lookAt(card);
        focusEnd(card.caption);
        get('details/', { src: options.src }).then(function (photo) {
            if (session !== options || !card.unchanged) {
                return;
            }
            card.photo = photo;
            paintCard(card);
            lookAt(card);
        }, function (error) {
            card.note.textContent = 'This photo can’t be edited. ' + error.message;
            card.note.hidden = false;
        });
    }

    function wordsOf(card) {
        return card.caption.innerHTML + '|' + card.credit.value.trim();
    }

    function focusEnd(field) {
        field.focus({ preventScroll: true });
        // only Chrome has a selection inside shadow roots
        var selection = ui.shadow.getSelection && ui.shadow.getSelection();
        if (selection && field.lastChild) {
            // collapseToEnd() fails when the browser isn't in front
            selection.collapse(field, field.childNodes.length);
        }
    }

    function close() {
        ui.dialog.close();
        tidyUp();
    }

    function tidyUp() {
        document.documentElement.style.overflow = '';
        dropFixing();
        stopAsking();
        if (session.edit) {
            cards = session.kept;
        }
        session = null;
    }

    function lockCards(locked) {
        ui.tray.querySelectorAll('.acts').forEach(function (acts) { acts.inert = locked; });
    }

    function unlessChanged(leave) {
        if (!fixing || !fixing.editor.changed()) {
            leave();
            return;
        }
        var keep = h('button', { type: 'submit', 'class': 'button primary', text: 'Keep editing' });
        var form = h('form', { 'aria-labelledby': 'lose' },
            h('h3', { id: 'lose', text: 'Discard your changes to this photo?' }),
            h('div', { 'class': 'answers' }, keep,
                h('button', { type: 'button', 'class': 'button', text: 'Discard changes', onclick: function () {
                    stopAsking();
                    leave();
                } })));
        form.addEventListener('submit', function (e) {
            e.preventDefault();
            stopAsking();
        });
        ask(form);
        keep.focus();
    }

    function dropFixing() {
        if (fixing) {
            fixing.editor.close();
            fixing = null;
            lockCards(false);
        }
    }

    function stepBack() {
        if (!ui.ask.hidden) {
            stopAsking();
        } else if (fixing) {
            unlessChanged(stopFixing);
        } else if (session.edit && !ui.library.hidden) {
            lookAt(cards[0]);
        } else if (!ui.look.hidden && !session.edit) {
            view('library');
        } else {
            close();
        }
    }

    function view(name) {
        ['library', 'look', 'fix'].forEach(function (key) { ui[key].hidden = key !== name; });
        ui.tools.hidden = name !== 'library';
        ui.title.textContent = name === 'fix' ? 'Crop or edit photo'
            : !session.edit ? 'Add photos'
                : name === 'library' ? 'Choose a different photo' : 'Edit photo';
        // the focused button may be gone, and shortcuts need focus in here
        if (!ui.shadow.activeElement) {
            ui[name].focus({ preventScroll: true });
        }
    }

    function problem(text) {
        ui.problem.textContent = text;
        ui.problem.hidden = !text;
    }

    var maxUpload = 0;
    var searchTimer;
    function searchSoon() {
        clearTimeout(searchTimer);
        searchTimer = setTimeout(function () {
            var q = ui.search.value.trim();
            if (q) {
                show('search', '', q);
            } else if (lib.mode === 'search') {
                show('latest');
            }
        }, 250);
    }

    function show(mode, folder, q) {
        lib = { mode: mode, folder: folder || '', q: q || '', page: 1, photos: [], request: lib.request };
        if (mode !== 'search') {
            ui.search.value = '';
        }
        lastPicked = null;
        dropFixing();
        paintFoot();
        view('library');
        ui.latest.setAttribute('aria-pressed', mode === 'latest');
        ui.folders.setAttribute('aria-pressed', mode === 'folder');
        ui.folderList.textContent = '';
        ui.grid.textContent = '';
        ui.scroller.scrollTop = 0;
        paintPlace();
        load();
    }

    function nextPage() {
        if (!lib.loading) {
            lib.page++;
            load();
        }
    }

    function load() {
        var mine = lib;
        var request = ++lib.request;
        lib.loading = true;
        ui.more.hidden = true;
        ui.message.textContent = 'Loading photos…';
        get('', { folder: lib.folder, q: lib.q, page: lib.page }).then(function (data) {
            if (request !== lib.request) {
                return;
            }
            mine.loading = false;
            data.folders.forEach(function (folder) { ui.folderList.append(folderButton(folder)); });
            data.photos.forEach(function (photo) {
                if (!inLibrary(photo)) {
                    mine.photos.push(photo);
                    ui.grid.append(tile(photo));
                }
            });
            maxUpload = data.max_upload;
            ui.more.hidden = !data.more;
            ui.message.textContent = '';
            if (!mine.photos.length) {
                ui.message.textContent = mine.mode === 'search'
                    ? 'No photos match “' + mine.q + '”.'
                    : data.folders.length ? '' : 'No photos here yet. Upload some, or drag them in.';
            }
            paintTiles();
        }, function (error) {
            if (request !== lib.request) {
                return;
            }
            mine.loading = false;
            ui.message.textContent = '';
            ui.message.append(h('p', { text: error.message }), h('button', {
                type: 'button', 'class': 'button', text: 'Try again', onclick: load
            }));
        });
    }

    function inLibrary(photo) {
        return lib.photos.some(function (other) { return other.path === photo.path; });
    }

    function putInLibrary(photo) {
        if ((lib.mode === 'latest' || (lib.mode === 'folder' && lib.folder === photo.folder)) && !inLibrary(photo)) {
            lib.photos.unshift(photo);
            ui.grid.prepend(tile(photo));
            if (!lib.loading) {
                ui.message.textContent = '';
            }
            paintTiles();
        }
    }

    function uploadFolder() {
        return !ui.library.hidden && lib.mode === 'folder' && lib.folder !== ROOT && lib.folder !== PHOTOGRAPHERS
            ? lib.folder : '';
    }

    function paintPlace() {
        ui.crumbs.textContent = '';
        if (lib.mode === 'folder') {
            var parts = lib.folder.split('/').slice(1);
            parts.forEach(function (part, i) {
                var path = ['uploads'].concat(parts.slice(0, i + 1)).join('/');
                var last = i === parts.length - 1;
                if (i) {
                    ui.crumbs.append(h('span', { 'class': 'slash', text: '/', 'aria-hidden': 'true' }));
                }
                ui.crumbs.append(last
                    ? h('b', { text: folderName(path) })
                    : h('button', { type: 'button', text: folderName(path), onclick: function () { show('folder', path); } }));
            });
            ui.crumbs.append(h('button', { type: 'button', 'class': 'new-folder', text: 'New folder', onclick: askFolder }));
        } else if (lib.mode === 'search') {
            ui.crumbs.append(h('b', { text: 'Results for “' + lib.q + '”' }));
        }
        if (session.edit) {
            ui.crumbs.append(h('button', { type: 'button', 'class': 'keep', text: 'Keep the current photo', onclick: stepBack }));
        }
        ui.crumbs.hidden = !ui.crumbs.children.length;
        ui.uploadText.textContent = 'Upload' + uploadPlace();
    }

    function uploadPlace() {
        var folder = uploadFolder();
        return folder ? ' to ' + folderName(folder) : '';
    }

    function askFolder() {
        var parent = lib.folder;
        var name = h('input', { type: 'text', maxlength: 80, placeholder: 'Folder name', 'aria-label': 'Folder name' });
        var form = h('form', { 'class': 'folder-form' }, name,
            h('button', { type: 'submit', 'class': 'button', text: 'Make folder' }),
            h('button', { type: 'button', 'class': 'plain', text: 'Cancel', onclick: paintPlace }));
        form.addEventListener('submit', function (e) {
            e.preventDefault();
            post('folder/', { parent: parent, name: name.value }).then(function (folder) {
                show('folder', folder.path);
            }, function (error) {
                name.setCustomValidity(error.message);
                name.reportValidity();
            });
        });
        name.addEventListener('input', function () { name.setCustomValidity(''); });
        ui.crumbs.textContent = '';
        ui.crumbs.append(form);
        name.focus();
    }

    function folderButton(folder) {
        return h('button', {
            type: 'button', 'class': 'folder', title: folder.path.slice(ROOT.length + 1),
            onclick: function () { show('folder', folder.path); }
        }, icon('folder'), h('span', { text: folder.name }));
    }

    function tile(photo) {
        var img = h('img', { src: thumbUrl(photo), alt: '', loading: 'lazy', decoding: 'async', draggable: 'false' });
        img.addEventListener('load', function () {
            img.classList.toggle('wide', img.naturalWidth / img.naturalHeight > 1.5);
            img.classList.add('ready');
        });
        var pick = h('button', {
            type: 'button', 'class': 'pick', 'aria-pressed': 'false',
            'aria-label': photo.name + (photo.credit ? ', ' + photo.credit : ''),
            title: photo.path.slice(ROOT.length + 1),
            onclick: function (e) { clicked(photo, e.shiftKey); }
        }, h('span', { 'class': 'frame' }, h('span', { 'class': 'print' }, img, h('span', { 'class': 'number' }))),
        lib.mode !== 'folder' && h('span', { 'class': 'by', text: photo.credit || (photo.folder === ROOT ? 'Main folder' : folderName(photo.folder)) }),
        h('span', { 'class': 'name', text: photo.name }));
        return h('div', { 'class': 'tile', 'data-path': photo.path }, pick,
            iconButton('enlarge', 'See larger', function () { looking = photo; lookAt(null); }, 'zoom'));
    }

    function paintTiles() {
        Array.prototype.forEach.call(ui.grid.children, function (el) {
            var n = indexOf(el.dataset.path);
            el.classList.toggle('chosen', n > -1);
            el.firstChild.setAttribute('aria-pressed', n > -1);
            el.querySelector('.number').textContent = n > -1 && !(session && session.edit) ? n + 1 : '';
        });
    }

    function indexOf(path) {
        return cards.findIndex(function (card) {
            return path && (card.photo.path === path || (card.original && card.original.path === path));
        });
    }

    function clicked(photo, range) {
        var i = lib.photos.indexOf(photo), last = lib.photos.indexOf(lastPicked);
        if (session.edit) {
            replaceWith(photo);
            return;
        }
        if (range && last > -1 && last !== i) {
            var step = i > last ? 1 : -1;
            for (var n = last + step; n !== i + step; n += step) {
                if (indexOf(lib.photos[n].path) < 0) {
                    choose(lib.photos[n]);
                }
            }
        } else if (indexOf(photo.path) > -1) {
            drop(cards[indexOf(photo.path)]);
        } else {
            choose(photo);
        }
        lastPicked = photo;
    }

    function choose(photo) {
        var card = makeCard(photo, { credit: photo.credit });
        cards.push(card);
        opened = card;
        drawCards(card);
        fetchDetails(card);
    }

    function fetchDetails(card) {
        var path = card.photo.path;
        get('details/', { path: path }).then(function (photo) {
            if (card.photo.path === path) {
                card.photo = photo;
                paintCard(card);
                if (looked === card && !ui.look.hidden) {
                    lookAt(card);
                }
            }
        }, function (error) {
            card.error = error.message;
            paintCard(card);
        });
    }

    function replaceWith(photo) {
        var card = cards[0];
        forget(card);
        card.photo = photo;
        newWords(card);
        paintCard(card);
        paintTiles();
        lookAt(card);
        fetchDetails(card);
    }

    function forget(card) {
        uploads.waiting = uploads.waiting.filter(function (job) { return job.card !== card; });
        if (card.preview) {
            URL.revokeObjectURL(card.preview);
        }
        card.job = card.original = card.edits = null;
        card.preview = card.error = '';
        card.uploading = card.unchanged = false;
        card.bar.hidden = true;
    }

    function newWords(card) {
        card.credit.value = card.photo.credit || '';
        card.label = 'Photo';
        card.alt.value = '';
        card.check = !!card.caption.textContent.trim();
    }

    function makeCard(photo, words) {
        var card = { photo: photo, label: words.label || 'Photo' };
        card.img = h('img', { alt: '', draggable: 'false' });
        card.big = h('img', { alt: '', draggable: 'false' });
        card.number = h('span', { 'class': 'place-number' });
        card.excerpt = h('span', { 'class': 'excerpt' });
        card.by = h('span', { 'class': 'by' });
        card.bar = h('progress', { max: 1, value: 0, hidden: true });
        card.note = h('p', { 'class': 'note', hidden: true });
        card.retry = h('button', { type: 'button', 'class': 'button small retry', text: 'Try again', hidden: true, onclick: function () {
            begin(card, card.job.file, card.job.folder);
            startUploads();
        } });
        card.big.addEventListener('error', function () { card.el.classList.add('broken'); });
        card.big.addEventListener('load', function () { card.el.classList.remove('broken'); });
        card.caption = h('div', {
            'class': 'field caption', contenteditable: 'true', role: 'textbox',
            'aria-label': 'Caption', 'data-placeholder': 'Who, what and where'
        });
        card.caption.innerHTML = words.caption || '';
        card.caption.addEventListener('keydown', function (e) {
            if (e.key === 'Enter') {
                e.preventDefault();
            }
        });
        card.caption.addEventListener('paste', function (e) {
            e.preventDefault();
            document.execCommand('insertText', false,
                e.clipboardData.getData('text/plain').replace(/\s+/g, ' '));
        });
        card.caption.addEventListener('drop', function (e) { e.preventDefault(); });
        card.suggest = h('button', { type: 'button', 'class': 'suggest', hidden: true, onclick: function () {
            card.caption.textContent = card.photo.suggested_caption;
            paintWords(card);
        } });
        card.caption.addEventListener('input', function () {
            if (card.check) {
                card.check = false;
                paintCard(card);
            }
            paintWords(card);
        });
        card.credit = h('input', {
            'class': 'field', type: 'text', placeholder: 'Photographer’s name',
            oninput: function () { paintWords(card); }
        });
        card.credit.value = words.credit || '';
        card.alt = h('input', {
            'class': 'field', type: 'text', maxlength: 200,
            placeholder: 'For blind readers'
        });
        card.alt.value = words.alt || '';

        var row = h('div', { 'class': 'row', title: 'Drag to reorder' },
            card.number, h('span', { 'class': 'thumb' }, card.img),
            // not a <button>, those can't be dragged in Firefox
            h('div', {
                'class': 'summary', role: 'button', tabindex: '0', onclick: function () { unfold(card); },
                onkeydown: function (e) {
                    if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        unfold(card);
                    }
                }
            }, card.excerpt, card.by),
            iconButton('bin', 'Remove', function () { drop(card); }));
        var print = h('div', { 'class': 'print', title: 'Drag to reorder' }, card.big);
        card.fixButton = fixButton(card, true);
        card.upButton = iconButton('up', 'Move earlier', function () { move(card, -1); });
        card.downButton = iconButton('down', 'Move later', function () { move(card, 1); });
        card.el = h('li', { 'class': 'card' }, row,
            h('div', { 'class': 'sheet' }, print,
                h('div', { 'class': 'acts' }, card.fixButton,
                    h('button', { type: 'button', 'class': 'button small', onclick: function () { lookAt(card); } }, icon('enlarge'), 'Enlarge'),
                    h('span', { 'class': 'gap' }), card.upButton, card.downButton,
                    iconButton('bin', 'Remove', function () { drop(card); }))),
            card.bar, card.note, card.retry,
            h('div', { 'class': 'words' },
                h('span', { 'class': 'label', text: 'Caption', onclick: function () { card.caption.focus(); } }), card.caption, card.suggest,
                h('label', {}, h('span', { 'class': 'label', text: 'Photo by' }), card.credit),
                h('label', {}, h('span', { 'class': 'label', text: 'Description' }), card.alt)));

        [row, print].forEach(function (grip) {
            grip.draggable = true;
            grip.addEventListener('dragstart', function (e) {
                dragged = card;
                e.dataTransfer.effectAllowed = 'move';
                e.dataTransfer.setData('text/plain', '');
                card.el.classList.add('moving');
            });
            grip.addEventListener('dragend', function () {
                card.el.classList.remove('moving');
                dragged = null;
            });
        });
        card.el.addEventListener('dragover', function (e) {
            if (!dragged) {
                return;
            }
            e.preventDefault();
            if (dragged === card) {
                return;
            }
            var from = cards.indexOf(dragged), to = cards.indexOf(card);
            var box = card.el.getBoundingClientRect();
            // past the middle, or tall and short cards swap forever
            if (from < to ? e.clientY > box.top + box.height / 2 : e.clientY < box.top + box.height / 2) {
                cards.splice(to, 0, cards.splice(from, 1)[0]);
                drawCards();
            }
        });
        paintCard(card);
        return card;
    }

    function unfold(card) {
        opened = card;
        drawCards(card);
        card.caption.focus({ preventScroll: true });
    }

    function paintWords(card) {
        var text = card.photo.suggested_caption;
        var caption = card.caption.textContent.trim();
        card.suggest.hidden = !text || !!caption;
        card.suggest.textContent = '';
        card.suggest.append(h('b', { text: 'Use the caption saved in the photo' }), h('span', { text: text || '' }));
        card.excerpt.textContent = caption || (card.error && card.photo.name) || 'No caption yet';
        card.excerpt.classList.toggle('none', !caption);
        card.by.textContent = card.credit.value.trim() || 'No photographer yet';
    }

    function listed(uses) {
        var names = uses.length > 4 ? uses.slice(0, 3).concat(uses.length - 3 + ' more') : uses.slice();
        var last = names.pop();
        return names.length ? names.join(', ') + ' and ' + last : last;
    }

    function stillUsed(uses) {
        return 'The original is still public because it is also used in ' + listed(uses) + '. Replace it there too.';
    }

    function paintCard(card) {
        var photo = card.photo;
        var src = card.preview || thumbUrl(photo);
        if (card.img.getAttribute('src') !== src) {
            card.img.src = card.big.src = src;
        }
        card.el.title = photo.name || '';
        card.fixButton.disabled = !photo.can_edit || !!card.uploading;
        var need = session && session.wide ? 882 : 750;
        var note = card.error
            || photo.warning
            || (photo.width && photo.width < need && 'This photo is only ' + photo.width + ' pixels wide, so it may look small or blurry.')
            || (card.check && 'Check that the caption matches the new photo.')
            || '';
        card.note.textContent = note;
        card.note.hidden = !note;
        card.retry.hidden = !card.error || !card.job;
        card.el.classList.toggle('failed', !!card.error);
        paintWords(card);
        paintFoot();
    }

    function drawCards(newest) {
        cards.forEach(function (card, i) {
            if (ui.cards.children[i] !== card.el) {
                ui.cards.insertBefore(card.el, ui.cards.children[i] || null);
            }
            card.el.classList.toggle('open', card === opened);
            card.number.textContent = i + 1;
            card.upButton.disabled = i === 0;
            card.downButton.disabled = i === cards.length - 1;
        });
        while (ui.cards.children.length > cards.length) {
            ui.cards.lastChild.remove();
        }
        ui.empty.hidden = cards.length > 0;
        if (newest) {
            newest.el.scrollIntoView({ block: 'nearest' });
        }
        paintTiles();
        paintFoot();
    }

    function paintFoot() {
        if (!session) {
            return;
        }
        var busy = cards.filter(function (card) { return card.uploading; }).length;
        var failed = cards.filter(function (card) { return card.error; }).length;
        var n = cards.length;
        ui.trayTitle.hidden = !!session.edit;
        ui.clear.hidden = !!session.edit || n < 2;
        ui.trayTitle.textContent = n ? plural(n, 'photo') + ' chosen' : 'No photos chosen yet';
        ui.swap.textContent = ui.dialog.classList.contains('show-tray') ? (session.edit ? 'Back to photo' : 'Back to photos')
            : session.edit ? 'Caption' : n ? 'Chosen (' + n + ')' : 'Chosen';
        ui.done.textContent = ui.finishing ? session.edit ? 'Saving…' : 'Inserting…'
            : fixing ? 'Finish editing first'
            : busy ? 'Uploading ' + plural(busy, 'photo') + '…'
                : session.edit ? 'Save changes'
                    : n ? 'Insert ' + plural(n, 'photo') : 'Insert photos';
        ui.stuck.hidden = !failed;
        ui.stuck.textContent = session.edit ? 'Choose a different photo to continue.'
            : failed === 1 ? 'One photo has a problem. Try again or remove it.'
                : failed + ' photos have a problem. Try again or remove them.';
        ui.done.disabled = !!(ui.finishing || fixing || busy || failed || !n);
    }

    function move(card, by) {
        var from = cards.indexOf(card);
        cards.splice(from + by, 0, cards.splice(from, 1)[0]);
        drawCards();
        card.el.scrollIntoView({ block: 'nearest' });
        var button = by < 0 ? card.upButton : card.downButton;
        (button.disabled ? (by < 0 ? card.downButton : card.upButton) : button).focus({ preventScroll: true });
    }

    function drop(card) {
        var i = cards.indexOf(card);
        cards = cards.filter(function (other) { return other !== card; });
        forget(card);
        if (opened === card) {
            opened = cards[i] || cards[i - 1] || null;
        }
        drawCards();
    }

    function addFiles(files, ask) {
        var skipped = [];
        files = Array.prototype.filter.call(files, function (file) {
            if (!USABLE.test(file.name) && !/^image\/(jpeg|png|gif|webp)$/.test(file.type)) {
                skipped.push(file.name + ' can’t be used. Save it as a JPEG first.');
            } else if (maxUpload && file.size > maxUpload) {
                skipped.push(file.name + ' is larger than ' + Math.floor(maxUpload / 1048576) + ' MB. Make it smaller first.');
            } else {
                return true;
            }
        });
        if (session.edit) {
            files = files.slice(0, 1);
        }
        problem(skipped.join('\n'));
        if (skipped.length && !files.length) {
            ui.dialog.classList.add('show-tray');
            paintFoot();
        }
        if (!files.length) {
            return;
        }
        var folder = ask ? '' : uploadFolder();
        if (folder) {
            queue(files, folder);
        } else {
            askWho(files);
        }
    }

    // Matches any part of the name, in any order, without accents and with one typo

    function simple(text) {
        return text.normalize('NFD').replace(/[\u0300-\u036f'\u2019.]/g, '').toLowerCase().replace(/[\s_-]+/g, ' ').trim();
    }

    function nearly(typed, word) {
        word = word.slice(0, typed.length + 1);
        for (var i = 0; i < typed.length && typed[i] === word[i]; i++) { /* find the first difference */ }
        var rest = typed.slice(i), other = word.slice(i);
        return typed.length > 3 && i > 0 && (
            other.indexOf(rest.slice(1)) === 0 || // one letter too many
            other.slice(1).indexOf(rest) === 0 || // one missing
            other.slice(1).indexOf(rest.slice(1)) === 0 || // one wrong
            (rest[0] === other[1] && rest[1] === other[0] && other.slice(2).indexOf(rest.slice(2)) === 0)); // swapped
    }

    // 0 is best, -1 is no match
    function matchName(typed, name) {
        var words = simple(name).split(' '), worst = 0;
        var all = simple(typed).split(' ').every(function (part) {
            var score = words.some(function (word) { return word.indexOf(part) === 0; }) ? 0
                : simple(name).indexOf(part) > -1 ? 1
                    : words.some(function (word) { return nearly(part, word); }) ? 2 : -1;
            worst = Math.max(worst, score);
            return score > -1;
        });
        return all ? worst : -1;
    }

    function findPeople(typed, people) {
        if (!typed) {
            return people.filter(function (person) { return person.path; });
        }
        var found = people.map(function (person, i) {
            return { person: person, score: matchName(typed, person.name), i: i };
        }).filter(function (match) { return match.score > -1; });
        var proper = found.filter(function (match) { return match.score < 2; });
        return (proper.length ? proper : found).sort(function (a, b) {
            return a.score - b.score || a.i - b.i;
        }).map(function (match) { return match.person; });
    }

    function askWho(files) {
        var many = files.length > 1;
        var people = null, shown = [], active = -1, person = null;
        var name = h('input', {
            'class': 'field', type: 'text', maxlength: 80, autocomplete: 'off', spellcheck: 'false',
            placeholder: 'Type a name', role: 'combobox', 'aria-expanded': 'true',
            'aria-controls': 'people', 'aria-autocomplete': 'list', 'aria-labelledby': 'who'
        });
        var list = h('ul', { 'class': 'people', id: 'people', role: 'listbox', 'aria-label': 'Photographers' });
        var hint = h('p', { 'class': 'hint', role: 'status' });
        var go = h('button', { type: 'submit', 'class': 'button primary', text: 'Upload' });

        function search() {
            var typed = name.value.trim().replace(/\s+/g, ' ');
            var exact = null;
            shown = findPeople(typed, people || []).slice(0, 30);
            (people || []).forEach(function (other) {
                if (typed && simple(other.name) === simple(typed)) {
                    exact = exact || other;
                }
            });
            person = exact;
            if (people && typed && !exact) {
                shown.push({ name: typed, path: '', added: true });
            }
            active = typed && shown.length ? Math.max(0, shown.indexOf(exact)) : -1;
            list.textContent = '';
            shown.forEach(function (other, i) {
                list.append(h('li', {
                    id: 'person-' + i, role: 'option', 'class': other.added ? 'added' : '',
                    onmousedown: function (e) { e.preventDefault(); }, // keeps the cursor in the field
                    onclick: function () { pick(other); }
                }, h('span', { text: other.added ? 'Add “' + other.name + '” as a new photographer' : other.name }),
                !other.added && h('span', { 'class': 'count', text: other.photos ? plural(other.photos, 'photo') : 'No photos yet' })));
            });
            paint();
        }

        function paint() {
            Array.prototype.forEach.call(list.children, function (el, i) {
                el.setAttribute('aria-selected', String(i === active));
            });
            if (active > -1) {
                name.setAttribute('aria-activedescendant', 'person-' + active);
                list.children[active].scrollIntoView({ block: 'nearest' });
            } else {
                name.removeAttribute('aria-activedescendant');
            }
            go.disabled = !person;
            hint.textContent = !people ? 'Loading names…'
                : 'Saved in the photographer’s folder and credited to them.';
        }

        function pick(other) {
            name.value = other.name;
            search();
            person = other;
            paint();
            go.focus();
        }

        function upload(folder) {
            stopAsking();
            queue(files, folder);
        }

        name.addEventListener('input', search);
        name.addEventListener('keydown', function (e) {
            if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && shown.length) {
                e.preventDefault();
                active = (active + (e.key === 'ArrowDown' ? 1 : active < 0 ? 0 : -1) + shown.length) % shown.length;
                paint();
            } else if (e.key === 'Enter' && !e.isComposing) {
                e.preventDefault();
                if (shown[active]) {
                    pick(shown[active]);
                }
            }
        });
        var form = h('form', {}, h('h3', { id: 'who', text: many ? 'Who took these ' + files.length + ' photos?' : 'Who took this photo?' }),
            name, list, hint, h('div', { 'class': 'answers' }, go,
                h('button', { type: 'button', 'class': 'button', text: 'I don’t know', onclick: function () { upload(ROOT); } }),
                h('button', { type: 'button', 'class': 'plain', text: 'Cancel', onclick: stopAsking })));
        form.addEventListener('submit', function (e) {
            e.preventDefault();
            if (!person || go.disabled) {
                return;
            }
            if (person.path) {
                upload(person.path);
                return;
            }
            go.disabled = true;
            post('folder/', { parent: PHOTOGRAPHERS, name: person.name }).then(function (made) {
                if (form.isConnected) {
                    upload(made.path);
                }
            }, function (error) {
                go.disabled = false;
                hint.textContent = error.message;
            });
        });
        get('people/', {}).then(function (data) {
            people = data.people;
            search();
        }, function (error) { hint.textContent = error.message; });
        ask(form);
        paint();
        name.focus();
    }

    function ask(form) {
        ui.ask.textContent = '';
        ui.ask.append(form);
        ui.ask.hidden = false;
        ui.header.inert = ui.body.inert = true;
    }

    function stopAsking() {
        var cancelled = ui.cancelled;
        ui.cancelled = null;
        ui.ask.hidden = true;
        ui.ask.textContent = '';
        ui.header.inert = ui.body.inert = false;
        if (cancelled) {
            cancelled();
        }
        if (session && ui.dialog.open && !ui.shadow.activeElement) {
            ui.dialog.focus();
        }
    }

    function queue(files, folder) {
        files.forEach(function (file, i) {
            var card = cards[0];
            if (!session.edit) {
                card = makeCard({ name: file.name, path: '', url: '' }, {});
                cards.push(card);
                opened = i ? opened : card;
            }
            begin(card, file, folder);
        });
        drawCards(opened);
        if (session.edit) {
            lookAt(cards[0]);
        }
        startUploads();
        cards[session.edit ? 0 : cards.indexOf(opened)].caption.focus({ preventScroll: true });
    }

    function begin(card, file, folder) {
        forget(card);
        card.photo = { name: file.name, path: '', url: '' };
        card.job = { card: card, file: file, folder: folder };
        card.uploading = true;
        card.preview = URL.createObjectURL(file);
        card.bar.hidden = false;
        card.bar.value = 0;
        uploads.waiting.push(card.job);
        paintCard(card);
    }

    function startUploads() {
        while (uploads.running < 2 && uploads.waiting.length) {
            upload(uploads.waiting.shift());
        }
    }

    function upload(job) {
        var card = job.card;
        var data = new FormData();
        data.append('folder', job.folder);
        data.append('photo', job.file);
        uploads.running++;
        send('POST', 'upload/', data, {
            progress: function (done) { card.bar.value = done; }
        }).then(function (photo) {
            putInLibrary(photo);
            // another photo may have been chosen meanwhile
            if (card.job === job) {
                card.job = null;
                card.photo = photo;
                if (session && session.edit && cards[0] === card) {
                    newWords(card);
                } else if (!card.credit.value) {
                    card.credit.value = photo.credit;
                }
            }
        }, function (error) {
            if (card.job === job) {
                card.error = error.message;
            }
        }).then(function () {
            uploads.running--;
            startUploads();
            if (card.job && card.job !== job) {
                return;
            }
            card.uploading = false;
            card.bar.hidden = true;
            paintCard(card);
            paintTiles();
            if (session && looked === card && !ui.look.hidden) {
                lookAt(card);
            }
        });
    }

    var dragDepth = 0;
    function dragFiles(e) {
        if (!e.dataTransfer || Array.prototype.indexOf.call(e.dataTransfer.types, 'Files') < 0) {
            return;
        }
        e.preventDefault();
        if (e.type === 'dragenter') {
            dragDepth++;
        } else if (e.type === 'dragleave') {
            dragDepth--;
        } else if (e.type === 'drop') {
            dragDepth = 0;
            if (ui.ask.hidden && !fixing) {
                addFiles(e.dataTransfer.files);
            }
        }
        ui.drop.hidden = dragDepth < 1;
        ui.dropText.textContent = 'Drop to upload' + uploadPlace();
    }

    // Without a card, this shows a photo from the library

    function lookAt(card) {
        var photo = card ? card.photo : looking;
        var img = h('img', { src: (card && card.preview) || bigUrl(photo), alt: '' });
        var bar = h('div', { 'class': 'bar' });
        if (!session.edit) {
            bar.append(h('button', { type: 'button', 'class': 'button', text: 'Back to photos', onclick: function () { view('library'); } }));
        }
        bar.append(h('span', { 'class': 'grow', text: photo.name || '' }));
        if (photo.original_url) {
            bar.append(h('a', {
                'class': 'plain', href: photo.original_url, target: '_blank', rel: 'noopener',
                title: 'Opens in a new tab, for staff only', text: 'See original'
            }));
        }
        ui.look.textContent = '';
        ui.look.append(h('div', { 'class': 'photo' }, img), bar);
        if (session.edit) {
            bar.append(
                h('button', { type: 'button', 'class': 'button', onclick: function () { show(lib.mode, lib.folder, lib.q); } },
                    icon('swap'), 'Choose a different photo'));
            bar.append(fixButton(card));
        } else if (!card) {
            var chosen = indexOf(photo.path) > -1;
            var prev = iconButton('prev', 'Previous photo', function () { browse(-1); });
            var next = iconButton('next', 'Next photo', function () { browse(1); });
            prev.disabled = lib.photos.indexOf(looking) === 0;
            next.disabled = lib.photos.indexOf(looking) === lib.photos.length - 1;
            bar.append(prev, next, h('button', {
                type: 'button', 'class': 'button',
                text: chosen ? 'Remove' : 'Choose this photo',
                onclick: function () { clicked(looking); if (!session.edit) { lookAt(null); } }
            }));
        } else {
            bar.append(fixButton(card));
        }
        looked = card;
        ui.look.dataset.browsing = card ? '' : 'yes';
        ui.dialog.classList.remove('show-tray');
        paintFoot();
        view('look');
    }

    function browse(by) {
        var to = lib.photos[lib.photos.indexOf(looking) + by];
        if (to) {
            looking = to;
            lookAt(null);
        }
    }

    function keys(e) {
        if (e.key === 'Escape') {
            e.preventDefault();
            if (e.composedPath()[0] === ui.search && ui.search.value) {
                ui.search.value = '';
                searchSoon();
            } else {
                stepBack();
            }
            return;
        }
        if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') {
            return;
        }
        var target = e.composedPath()[0];
        if (!ui.look.hidden && ui.look.dataset.browsing && !target.isContentEditable && target.tagName !== 'INPUT') {
            browse(e.key === 'ArrowLeft' ? -1 : 1);
        }
    }

    // Starts from the original, so that earlier edits can still be changed

    function startFixing(card) {
        var photo = card.original || card.photo;
        fixing = { card: card, tray: ui.dialog.classList.contains('show-tray') };
        lockCards(true);
        var mine = fixing;
        ui.dialog.classList.remove('show-tray');
        paintFoot();
        view('fix');
        fixing.editor = new window.GUPhotoEditor(ui.fix, { h: h, icon: icon, iconButton: iconButton }, {
            photo: photo, src: bigUrl(photo), edits: card.edits, wasEdited: !!card.original,
            onCancel: stopFixing,
            onSave: function (edits) {
                var hides = edits && edits.areas.length;
                var hideOriginal = true;
                return (hides ? askOriginal(photo) : Promise.resolve(null)).then(function (answer) {
                    hideOriginal = !answer || answer.hide;
                    return !edits ? photo : post('edit/', {
                        path: photo.path, edits: JSON.stringify(edits), hide_original: hideOriginal ? '1' : '0'
                    }).then(function (made) {
                        if (hides) {
                            made.warning = !hideOriginal
                                ? 'The original is still public and shows what you hid.'
                                : answer.uses.length ? stillUsed(answer.uses) : '';
                        }
                        return made;
                    });
                }).then(function (made) {
                    if (fixing !== mine) {
                        return;
                    }
                    forget(card);
                    card.photo = made;
                    if (edits) {
                        made.suggested_caption = photo.suggested_caption;
                        card.original = photo;
                        card.edits = edits;
                    }
                    paintCard(card);
                    paintTiles();
                    mine.tray = mine.tray || !!made.warning; // phones show the warning in the tray
                    stopFixing();
                });
            }
        });
        ui.fix.focus({ preventScroll: true });
    }

    // Rejects with an empty message if they cancel
    function askOriginal(photo) {
        return get('uses/', {
            path: photo.path, page: location.pathname, src: session.edit ? session.src : ''
        }).then(function (data) {
            return new Promise(function (resolve, reject) {
                function answer(hide) {
                    ui.cancelled = null;
                    stopAsking();
                    resolve({ hide: hide, uses: data.uses });
                }
                if (!fixing) {
                    reject(new Error(''));
                    return;
                }
                var staff = h('button', { type: 'submit', 'class': 'button primary', text: 'Staff only' });
                var form = h('form', { 'aria-labelledby': 'whose', 'aria-describedby': 'danger' },
                    h('h3', { id: 'whose', text: 'Who can see the original photo?' }),
                    h('p', { id: 'danger', 'class': 'danger', text: 'The original still shows what you hid. If it stays public, anyone with the link can see it.' }),
                    h('p', { text: 'If you choose staff only, the original and its crops leave the photo library when you save the article. ' +
                        'Staff can still open it in the admin, under Redacted photos. Copies that people have already saved are not affected.' }),
                    data.uses.length > 0 && h('p', { 'class': 'also', text: 'It is also used in ' + listed(data.uses) +
                        ', so it stays public until you replace it there.' }),
                    h('div', { 'class': 'answers' }, staff,
                        h('button', { type: 'button', 'class': 'button', text: 'Keep it public', onclick: function () { answer(false); } }),
                        h('button', { type: 'button', 'class': 'plain', text: 'Cancel', onclick: stopAsking })));
                form.addEventListener('submit', function (e) {
                    e.preventDefault();
                    answer(true);
                });
                ui.cancelled = function () { reject(new Error('')); };
                ask(form);
                staff.focus();
            });
        });
    }

    function stopFixing() {
        var card = fixing.card, tray = fixing.tray;
        dropFixing();
        paintFoot();
        if (session.edit) {
            lookAt(card);
        } else {
            view('library');
        }
        ui.dialog.classList.toggle('show-tray', tray);
        paintFoot();
    }

    function fixButton(card, small) {
        var button = h('button', {
            type: 'button', 'class': 'button' + (small ? ' small' : ''), title: 'Crop, turn, blur, redact, highlight or brighten',
            onclick: function () { startFixing(card); }
        }, icon('crop'), 'Crop or edit');
        button.disabled = !card.photo.can_edit;
        return button;
    }

    function finish() {
        var mine = session;
        var chosen = cards.slice();
        var changed = chosen.filter(function (card) { return !card.unchanged; });
        ui.finishing = true;
        problem('');
        paintFoot();
        var body = new URLSearchParams({ wide: session.wide ? '1' : '0' });
        changed.forEach(function (card) { body.append('path', card.photo.path); });
        (changed.length ? send('POST', 'use/', body) : Promise.resolve({ srcs: [] })).then(function (data) {
            ui.finishing = false;
            if (session !== mine) {
                paintFoot();
                return;
            }
            var photos = chosen.map(function (card) {
                if (mine.edit && card.before === wordsOf(card)) {
                    return finished(card, null); // caption not touched
                }
                var words = document.createElement('div');
                words.innerHTML = card.caption.innerHTML;
                var html = splitCaption(words.innerHTML);
                var credit = card.credit.value.trim() || html.credit;
                return finished(card, joinCaption(html.html, card.label, credit));
            });
            function finished(card, caption) {
                return {
                    src: card.unchanged ? null : data.srcs[changed.indexOf(card)],
                    alt: card.alt.value.trim(), caption: caption
                };
            }
            chosen.forEach(function (card) {
                if (card.preview) {
                    URL.revokeObjectURL(card.preview);
                }
            });
            if (!mine.edit) {
                cards = [];
            }
            close();
            mine.onDone(photos);
        }, function (error) {
            ui.finishing = false;
            paintFoot();
            problem(error.message);
        });
    }

    window.GUPhotos = { add: add, edit: edit };
})();
