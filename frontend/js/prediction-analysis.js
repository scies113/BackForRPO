(() => {
    const dialog = document.getElementById('analysis-dialog');
    const body = document.getElementById('analysis-body');
    const form = document.getElementById('analysis-form');
    const controls = document.getElementById('analysis-controls');
    const squads = document.getElementById('analysis-squads');
    const run = document.getElementById('analysis-run');
    const status = document.getElementById('analysis-result-status');
    const comparison = document.getElementById('analysis-comparison');
    const tabs = [...dialog.querySelectorAll('[role="tab"]')];
    const sides = ['home', 'away'];
    const positions = ['GK', 'DL', 'DC', 'DR', 'DML', 'DMC', 'DMR', 'ML', 'MC', 'MR', 'AML', 'AMC', 'AMR', 'FWL', 'FW', 'FWR'];
    const decimal = new Intl.NumberFormat('ru-RU', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
    const date = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'medium', timeZone: 'UTC' });
    let active = null;

    function el(tag, text, className) {
        const node = document.createElement(tag);
        if (text !== undefined) node.textContent = text;
        if (className) node.className = className;
        return node;
    }

    function tabSelect(target) {
        for (const tab of tabs) {
            const selected = tab === target;
            tab.setAttribute('aria-selected', String(selected));
            tab.tabIndex = selected ? 0 : -1;
            document.getElementById(tab.getAttribute('aria-controls')).hidden = !selected;
        }
    }

    function fixtureTeam(team, side) {
        const aliases = { 'Man Utd': 'Man United', 'Nottingham Forest': "Nott'm Forest", 'Sheff Utd': 'Sheffield United', WBA: 'West Brom' };
        const teamBox = el('div', undefined, 'analysis-fixture-team');
        const logo = el('span', undefined, 'analysis-fixture-logo');
        const img = el('img');
        img.alt = '';
        img.addEventListener('error', () => { logo.textContent = team.name.slice(0, 3).toUpperCase(); });
        img.src = `/static/foto/logos/${encodeURIComponent(aliases[team.name] || team.name)}.svg`;
        logo.append(img);
        teamBox.append(logo, el('strong', team.name), el('small', side === 'home' ? 'Хозяева' : 'Гости', `analysis-${side}`));
        return teamBox;
    }

    function renderStats(lineups) {
        document.getElementById('analysis-snapshot').textContent = `Срез данных · ${date.format(new Date(lineups.snapshot_date))}`;
        const statRows = [
            ['expected_goals', 'Ожидаемые голы', '', 2],
            ['elo', 'Рейтинг Elo', '', 0],
            ['xg_elo', 'Рейтинг xG-Elo', '', 0],
            ['rest_days', 'Отдых перед матчем', ' дн.', 1],
            ['fpl_value', 'Стоимость XI в FPL', ' млн £', 1],
        ];
        const rows = statRows.map(([key, label, unit, digits]) => {
            const home = lineups.home[key];
            const away = lineups.away[key];
            const format = (value) => value.toLocaleString('ru-RU', { maximumFractionDigits: digits }) + unit;
            const row = el('div', undefined, 'analysis-stat');
            const bars = el('div', undefined, 'analysis-stat-bars');
            bars.setAttribute('aria-hidden', 'true');
            for (const value of [home, away]) {
                const bar = el('span');
                bar.style.flexGrow = Math.max(0, value);
                bars.append(bar);
            }
            row.append(el('strong', format(home), 'analysis-home'), el('span', label), el('strong', format(away), 'analysis-away'), bars);
            return row;
        });
        document.getElementById('analysis-stat-list').replaceChildren(...rows);
    }

    function rosterChoice(player, side, kind) {
        const input = el('input');
        input.type = 'checkbox';
        input.dataset.choice = kind;
        input.name = `${side}_${kind}`;
        input.value = player.id;
        input.checked = kind === 'xi' && player.starter;
        input.setAttribute('aria-label', `${kind === 'xi' ? 'Старт' : 'Травма'} — ${player.name}`);
        return input;
    }

    function renderSquad(team, side) {
        const squad = document.getElementById('analysis-squad-template').content.firstElementChild.cloneNode(true);
        squad.dataset.side = side;
        const heading = squad.querySelector('h4');
        heading.textContent = team.name;
        heading.classList.add(`analysis-${side}`);
        if (team.lineup_date) {
            squad.querySelector('[data-squad-date]').textContent = `Заявка · ${date.format(new Date(team.lineup_date))}`;
        }
        const rows = team.players.map((player) => {
            const row = el('tr');
            const name = el('th', player.name);
            name.scope = 'row';
            name.append(el('small', player.position));
            const xi = el('td');
            xi.append(rosterChoice(player, side, 'xi'));
            const injured = el('td');
            injured.append(rosterChoice(player, side, 'injured'));
            row.append(el('td', player.shirt_number ?? '—'), name, xi, injured);
            return row;
        });
        squad.querySelector('tbody').append(...rows);
        return squad;
    }

    function selectedPlayers(side) {
        return [...squads.querySelectorAll(`input[name="${side}_xi"]:checked`)].map((input) => Number(input.value));
    }

    function formationRows(formation) {
        const digits = (formation.match(/\d/g) || []).map(Number);
        return digits.length >= 2 && digits.every((n) => n > 0) && digits.reduce((sum, n) => sum + n, 0) === 10 ? digits : [4, 3, 3];
    }

    function pitchPlayers(team, side, ids) {
        const roster = team.players.filter((player) => ids.includes(player.id));
        roster.sort((a, b) => positions.indexOf(a.position) - positions.indexOf(b.position));
        const firstKeeper = roster[0]?.position === 'GK' ? roster.shift() : null;
        let offset = 0;
        const shape = formationRows(team.formation);
        const rows = [firstKeeper ? [firstKeeper] : [], ...shape.map((size) => {
            const line = roster.slice(offset, offset + size);
            offset += size;
            return line;
        })];
        // An XI chosen without a goalkeeper still has eleven visible markers.
        if (offset < roster.length) rows[rows.length - 1].push(...roster.slice(offset));
        return rows.flatMap((row, index) => row.map((player, column) => {
            const marker = el('div', undefined, 'analysis-pitch-player');
            marker.dataset.side = side;
            marker.title = player.shirt_number ? `№ ${player.shirt_number} · ${player.name}` : player.name;
            const y = 9 + index * (33 / shape.length);
            marker.style.setProperty('--player-x', `${10 + (column + .5) * 80 / row.length}%`);
            marker.style.setProperty('--player-y', `${side === 'home' ? y : 100 - y}%`);
            const names = player.name.split(' ');
            const label = names.length > 1 ? `${names[0][0]}. ${names.slice(1).join(' ')}` : player.name;
            marker.append(el('span', player.shirt_number ?? '—', 'analysis-pitch-number'), el('small', label));
            return marker;
        }));
    }

    function syncLineups() {
        const markers = [];
        const counts = sides.map((side) => {
            const ids = selectedPlayers(side);
            const team = active.lineups[side];
            const squad = squads.querySelector(`[data-side="${side}"]`);
            squad.querySelector('.analysis-count').textContent = `Выбрано ${ids.length} из 11`;
            markers.push(...pitchPlayers(team, side, ids));
            return ids.length;
        });
        document.getElementById('analysis-pitch-players').replaceChildren(...markers);
        run.disabled = active.running || counts.some((n) => n !== 11);
        return counts.every((n) => n === 11);
    }

    async function openAnalysis(button) {
        const session = { matchID: Number(button.dataset.analysisMatch), running: false };
        active = session;
        const loadStatus = document.getElementById('analysis-load-status');
        const kickoff = document.getElementById('analysis-match-date');
        kickoff.dateTime = button.dataset.analysisDate;
        kickoff.textContent = button.dataset.analysisDate ? formatDateShort(button.dataset.analysisDate) : '';
        form.reset();
        controls.disabled = false;
        status.textContent = '';
        comparison.replaceChildren();
        body.hidden = true;
        loadStatus.textContent = 'Загружаем данные модели…';
        dialog.querySelectorAll('details').forEach((details) => { details.open = false; });
        tabSelect(tabs[0]);
        dialog.showModal();
        dialog.scrollTop = 0;
        try {
            const lineups = await API.getAnalysisLineups(session.matchID);
            if (session !== active) return;
            session.lineups = lineups;
            document.getElementById('analysis-fixture').replaceChildren(
                fixtureTeam(lineups.home, 'home'), el('span', '–', 'analysis-fixture-versus'), fixtureTeam(lineups.away, 'away'),
            );
            renderStats(lineups);
            for (const input of form.querySelectorAll('input[name^="weather_"]')) {
                input.placeholder = String(lineups.weather[input.name.slice('weather_'.length)]);
            }
            squads.replaceChildren(...sides.map((side) => renderSquad(lineups[side], side)));
            document.getElementById('analysis-pitch-labels').replaceChildren(...sides.map((side) => {
                const team = lineups[side];
                return el('span', `${team.name} · ${formationRows(team.formation).join('–')}`, `analysis-${side}`);
            }));
            syncLineups();
            body.hidden = false;
            loadStatus.textContent = '';
        } catch (error) {
            if (active === session) loadStatus.textContent = error.message;
        }
    }

    function showComparison(result) {
        const table = el('table', undefined, 'analysis-comparison');
        table.setAttribute('aria-label', 'Сравнение вероятностей исходов матча');
        const header = table.createTHead().insertRow();
        const columns = ['Исход', 'V3-B', 'V3-C', 'Δ п.п.'];
        for (const label of columns) {
            const cell = el('th', label);
            cell.scope = 'col';
            header.append(cell);
        }
        header.cells[1].append(el('small', result.baseline.model_version));
        header.cells[2].append(el('small', result.scenario.model_version));
        const results = table.createTBody();
        for (const [key, label] of [['home_win_prob', 'Хозяева'], ['draw_prob', 'Ничья'], ['away_win_prob', 'Гости']]) {
            const row = results.insertRow();
            const name = el('th', label);
            name.scope = 'row';
            row.append(name);
            const baseline = result.baseline[key];
            const scenario = result.scenario[key];
            const delta = Number((scenario - baseline).toFixed(1));
            row.insertCell().textContent = `${decimal.format(baseline)}%`;
            row.insertCell().textContent = `${decimal.format(scenario)}%`;
            const difference = row.insertCell();
            difference.textContent = `${delta > 0 ? '+' : ''}${decimal.format(delta || 0)}`;
            if (delta !== 0) difference.className = delta > 0 ? 'analysis-increase' : 'analysis-decrease';
        }
        comparison.replaceChildren(table);
    }

    document.getElementById('content').addEventListener('click', (event) => {
        const button = event.target.closest('button[data-analysis-match]');
        if (button) openAnalysis(button);
    });
    dialog.querySelector('[data-analysis-close]').addEventListener('click', () => dialog.close());
    dialog.addEventListener('close', () => { active = null; });
    dialog.querySelector('[data-analysis-go]').addEventListener('click', (event) => {
        const tab = document.getElementById(event.currentTarget.dataset.analysisGo);
        tabSelect(tab);
        tab.focus();
    });
    for (const [index, tab] of tabs.entries()) {
        tab.addEventListener('click', () => tabSelect(tab));
        tab.addEventListener('keydown', (event) => {
            const targets = { ArrowLeft: (index + tabs.length - 1) % tabs.length, ArrowRight: (index + 1) % tabs.length, Home: 0, End: tabs.length - 1 };
            const next = tabs[targets[event.key]];
            if (next) {
                event.preventDefault();
                tabSelect(next);
                next.focus();
            }
        });
    }

    form.addEventListener('change', (event) => {
        const input = event.target;
        if (input.dataset.choice === 'xi' && input.checked) {
            const squad = input.closest('.analysis-squad');
            if (selectedPlayers(squad.dataset.side).length > 11) {
                input.checked = false;
                squad.querySelector('.analysis-count').textContent = 'Выбрано 11 из 11. Снимите отметку с игрока для замены.';
                return;
            }
        }
        if (input.dataset.choice === 'injured') {
            const xi = input.closest('tr').querySelector('[data-choice="xi"]');
            xi.disabled = input.checked;
            if (input.checked) xi.checked = false;
        }
        if (input.dataset.choice) syncLineups();
        if (comparison.childElementCount) {
            comparison.replaceChildren();
            status.textContent = 'Параметры изменены. Сравните модели заново.';
        }
    });

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        const session = active;
        if (!session?.lineups || session.running || !syncLineups()) return;
        const data = new FormData(form);
        const scenario = {};
        for (const side of sides) {
            scenario[`${side}_xi`] = data.getAll(`${side}_xi`).map(Number);
            scenario[`${side}_injured`] = data.getAll(`${side}_injured`).map(Number);
        }
        for (const input of form.querySelectorAll('input[type="number"]')) {
            if (input.value !== '') scenario[input.name] = input.valueAsNumber;
        }
        session.running = true;
        controls.disabled = true;
        comparison.replaceChildren();
        status.textContent = 'Сравниваем прогнозы…';
        try {
            const result = await API.comparePredictions(session.matchID, scenario);
            if (active === session) {
                showComparison(result);
                status.textContent = 'Сценарий рассчитан.';
            }
        } catch (error) {
            if (active === session) status.textContent = error.message;
        } finally {
            if (active === session) {
                session.running = false;
                controls.disabled = false;
                syncLineups();
            }
        }
    });
})();
