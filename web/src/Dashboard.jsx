import { useEffect, useRef, useState } from 'react';
import { getTopic } from './study.js';
import { Glyph } from './WorkspaceIcons.jsx';

const weekDays = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];
const dayLabel = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'long', timeZone: 'UTC' });
const monthLabel = new Intl.DateTimeFormat('ru-RU', { month: 'short', timeZone: 'UTC' });
const levels = ['', 'Начальный', 'Базовый', 'Повышенный'];

export function Dashboard({ data, onOpen }) {
  const [selectedDay, setSelectedDay] = useState(null);
  const calendarScroll = useRef(null);
  useEffect(() => { calendarScroll.current.scrollLeft = calendarScroll.current.scrollWidth; }, []);
  const byDate = new Map();
  for (const item of data.activity) {
    if (!byDate.has(item.date)) byDate.set(item.date, []);
    byDate.get(item.date).push(item);
  }
  const start = new Date(`${data.start}T00:00:00Z`);
  const today = new Date(`${data.today}T00:00:00Z`);
  const days = Array.from({ length: 182 }, (_, index) => {
    const date = new Date(start);
    date.setUTCDate(start.getUTCDate() + index);
    const key = date.toISOString().slice(0, 10);
    const topics = byDate.get(key) ?? [];
    return { date, key, topics, count: topics.reduce((total, item) => total + item.turns + item.works, 0) };
  });
  const selected = days.find(day => day.key === selectedDay) ?? days.findLast(day => day.count > 0) ?? days.find(day => day.key === data.today);
  const monthMarkers = days.filter((day, index) => index % 7 === 0 &&
    (index === 0 || day.date.getUTCMonth() !== days[index - 7].date.getUTCMonth()) && day.date <= today);
  const busyDays = byDate.size;
  const studied = new Set(data.activity.map(item => item.id)).size;
  const solved = data.stats.reduce((total, item) => total + item.solved, 0);

  return <div className="ws-content-inner ws-dashboard">
    <header className="ws-page-title"><h1>Дашборд</h1></header>
    <div className="ws-metrics">
      <article><Glyph name="clock" /><span>Дней занятий</span><strong>{busyDays}</strong></article>
      <article><Glyph name="topics" /><span>Тем в работе</span><strong>{studied}</strong></article>
      <article><Glyph name="check" /><span>Задач решено</span><strong>{solved}</strong></article>
    </div>
    <section className="ws-activity" aria-labelledby="activity-title">
      <h2 id="activity-title">Активность по темам</h2><p className="ws-muted">Последние 26 недель</p>
      <div className="ws-calendar-scroll" ref={calendarScroll} tabIndex={0} aria-label="Календарь занятий, прокручивается по горизонтали">
        <div className="ws-calendar">
          {monthMarkers.map(day => <span className="ws-calendar-month" key={day.key} style={{ gridColumn: 2 + days.indexOf(day) / 7 }}>{monthLabel.format(day.date)}</span>)}
          {weekDays.map((day, index) => <span className="ws-calendar-weekday" key={day} style={{ gridRow: index + 2 }}>{day}</span>)}
          {days.map((day, index) => {
            if (day.date > today) return null;
            const label = `${dayLabel.format(day.date)} · ${day.topics.map(item => item.name).join(', ') || 'занятий нет'}`;
            const position = { gridRow: index % 7 + 2, gridColumn: Math.floor(index / 7) + 2 };
            const shade = Math.min(4, day.count);
            return day.count > 0 ? <button type="button" key={day.key} className="ws-calendar-day" style={position} data-shade={shade}
              title={label} aria-label={label} aria-pressed={selected?.key === day.key} onClick={() => setSelectedDay(day.key)} /> :
              <span key={day.key} className="ws-calendar-day" style={position} data-shade={0} title={label} aria-hidden="true" />;
          })}
        </div>
      </div>
      <div className="ws-calendar-legend" aria-hidden="true">Меньше{[0, 1, 2, 3, 4].map(shade => <span className="ws-calendar-day" data-shade={shade} key={shade} />)}Больше</div>
      <div className="ws-calendar-detail" aria-live="polite">
        <strong>{dayLabel.format(selected.date)}</strong>
        {selected.topics.length ? selected.topics.map(item => <button className="ws-link ws-inline" key={item.id} type="button" onClick={() => onOpen(item.id)}>
          <Glyph name="topics" size={16} />{item.name}<span className="ws-muted">{[item.turns && `Реплик ${item.turns}`, item.works && `Работ ${item.works}`].filter(Boolean).join(' · ')}</span>
        </button>) : <p className="ws-muted">В этот день занятий не было.</p>}
      </div>
    </section>
    <section className="ws-dashboard-progress"><h2>Прогресс по темам</h2>
      {data.stats.length ? <div className="ws-stats">{data.stats.map(item => <article key={item.topic}>
        <div><h3>{getTopic(item.topic)?.title ?? item.topic}</h3><p>Решено задач: {item.solved}</p></div>
        <div><strong>{item.solved || item.answered ? `${levels[item.difficulty]} уровень` : 'Уровень пока оценивается'}</strong>
          {item.answered > 0 && <p>Ответы в проверочных: {item.correct} из {item.answered}</p>}</div>
      </article>)}</div> : <p className="ws-muted">Здесь появятся результаты занятий.</p>}
    </section>
  </div>;
}
