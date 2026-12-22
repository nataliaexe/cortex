import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Archive, Check, Clock3, Plus, Wallet } from 'lucide-react';
import {
  addLearningProgress,
  archiveInboxItem,
  completeCommitment,
  completePersistentAlarm,
  createCommitment,
  createIdea,
  createInboxItem,
  createLearningPlan,
  createPersistentAlarm,
  createTransaction,
  fetchCommitments,
  fetchFinanceSummary,
  fetchInbox,
  fetchIdeas,
  fetchLearningPlans,
  fetchPendingAlarms,
  fetchPersistentAlarms,
  fetchToday,
  fetchTransactions,
  setFocus,
  toggleFocus,
  skipCommitment,
  updateIdea,
} from '@/lib/api';
import type { FocusTask } from '@/lib/api';
import { useApp } from '@/store/app';
import { useToast } from '@/components/ui/Toast';

function Page({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-5xl space-y-4 p-4 sm:p-6">
        <h1 className="text-xl font-semibold text-fg-base">{title}</h1>
        {children}
      </div>
    </div>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <div className="py-8 text-center text-sm text-fg-dim">{children}</div>;
}

export function TodayView() {
  const query = useQuery({ queryKey: ['today'], queryFn: fetchToday, refetchInterval: 60_000 });
  const { setCurrentView } = useApp();
  const data = query.data;
  return (
    <Page title={`Hoje${data ? ` - ${new Date(`${data.date}T12:00:00`).toLocaleDateString('pt-BR')}` : ''}`}>
      {query.isLoading && <Empty>Carregando...</Empty>}
      {query.isError && <Empty>Erro ao carregar o resumo do dia.</Empty>}
      {data && (
        <>
          <FocusCard day={data.date} tasks={data.focus} />
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <SummaryCard label="Eventos" value={data.events.length} onClick={() => setCurrentView('calendar')} />
            <SummaryCard label="Compromissos hoje" value={data.commitments_due.length} onClick={() => setCurrentView('commitments')} />
            <SummaryCard label="Inbox pendente" value={data.pending_inbox_count} onClick={() => setCurrentView('inbox')} />
            <SummaryCard label="Ideias em semente" value={data.seed_ideas.length} onClick={() => setCurrentView('ideas')} />
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <section className="panel p-4">
              <h2 className="mb-3 text-sm font-semibold">Agenda</h2>
              {data.events.length === 0 ? <Empty>Sem eventos para hoje.</Empty> : data.events.map((event) => (
                <div key={event.id} className="border-t border-bg-border py-2 text-sm">
                  <span className="mr-2 font-mono text-fg-dim">{new Date(event.start_at).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}</span>
                  <span>{event.title}</span>
                </div>
              ))}
            </section>
            <section className="panel p-4">
              <h2 className="mb-3 text-sm font-semibold">Pendencias</h2>
              {data.overdue.length === 0 && data.commitments_due.length === 0 ? <Empty>Sem compromissos pendentes para hoje.</Empty> : (
                [...data.overdue, ...data.commitments_due].map((item) => (
                  <div key={item.id} className="border-t border-bg-border py-2 text-sm">
                    <span>{item.title}</span>
                    <span className="ml-2 text-xs text-fg-dim">{item.status}</span>
                  </div>
                ))
              )}
            </section>
            <section className="panel p-4">
              <h2 className="mb-3 text-sm font-semibold">Blocos de foco</h2>
              {data.time_blocks.length === 0 ? <Empty>Nenhum bloco planejado para hoje.</Empty> : data.time_blocks.map((block) => (
                <div key={block.id} className="border-t border-bg-border py-2 text-sm">
                  {block.title}<span className="ml-2 text-xs text-fg-dim">{block.duration_minutes} min</span>
                </div>
              ))}
            </section>
            <section className="panel p-4">
              <h2 className="mb-3 text-sm font-semibold">Ideias para explorar</h2>
              {data.seed_ideas.length === 0 ? <Empty>Nenhuma ideia em semente.</Empty> : data.seed_ideas.slice(0, 5).map((idea) => (
                <div key={idea.id} className="border-t border-bg-border py-2 text-sm">{idea.title}</div>
              ))}
            </section>
          </div>
        </>
      )}
    </Page>
  );
}

function FocusCard({ day, tasks }: { day: string; tasks: FocusTask[] }) {
  const queryClient = useQueryClient();
  const [drafts, setDrafts] = useState(['', '', '']);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['today'] });
  const save = useMutation({ mutationFn: (titles: string[]) => setFocus(day, titles), onSuccess: refresh });
  const toggle = useMutation({
    mutationFn: (task: FocusTask) => toggleFocus(day, task.position, !task.done_at),
    onSuccess: refresh,
  });
  const done = tasks.filter((t) => t.done_at).length;

  return (
    <section className="panel p-4">
      <div className="mb-3 flex items-baseline justify-between">
        <h2 className="text-sm font-semibold">Foco do dia</h2>
        {tasks.length > 0 && <span className="text-xs text-fg-dim">{done}/{tasks.length} feitas</span>}
      </div>
      {tasks.length > 0 ? (
        tasks.map((task) => (
          <label key={task.id} className="flex cursor-pointer items-center gap-3 border-t border-bg-border py-2 text-sm">
            <input
              type="checkbox"
              checked={Boolean(task.done_at)}
              onChange={() => toggle.mutate(task)}
              className="h-4 w-4 accent-accent"
            />
            <span className={task.done_at ? 'text-fg-dim line-through' : ''}>{task.title}</span>
          </label>
        ))
      ) : (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            const titles = drafts.map((d) => d.trim()).filter(Boolean);
            if (titles.length) save.mutate(titles);
          }}
        >
          <p className="text-xs text-fg-dim">Quais as 3 coisas que fariam hoje valer a pena?</p>
          {drafts.map((value, i) => (
            <input
              key={i}
              value={value}
              onChange={(e) => setDrafts(drafts.map((d, j) => (j === i ? e.target.value : d)))}
              placeholder={`Tarefa ${i + 1}`}
              className="input w-full"
            />
          ))}
          <button type="submit" className="btn-primary px-3 py-1.5 text-sm" disabled={save.isPending}>
            Definir foco
          </button>
        </form>
      )}
    </section>
  );
}

function SummaryCard({ label, value, onClick }: { label: string; value: number; onClick: () => void }) {
  return (
    <button onClick={onClick} className="panel p-4 text-left hover:border-accent/50">
      <div className="text-xs text-fg-dim">{label}</div>
      <div className="mt-1 text-2xl font-semibold">{value}</div>
    </button>
  );
}

export function InboxView() {
  const [content, setContent] = useState('');
  const queryClient = useQueryClient();
  const toast = useToast();
  const query = useQuery({ queryKey: ['personal-inbox'], queryFn: () => fetchInbox('pending') });
  const add = useMutation({
    mutationFn: () => createInboxItem(content.trim()),
    onSuccess: () => { setContent(''); queryClient.invalidateQueries({ queryKey: ['personal-inbox'] }); },
    onError: (error: Error) => toast.push({ kind: 'error', title: 'Erro ao salvar', description: error.message }),
  });
  const archive = useMutation({
    mutationFn: archiveInboxItem,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['personal-inbox'] }),
  });
  return (
    <Page title="Inbox">
      <form className="panel flex gap-2 p-3" onSubmit={(event) => { event.preventDefault(); if (content.trim()) add.mutate(); }}>
        <input className="input" value={content} onChange={(event) => setContent(event.target.value)} placeholder="Capture uma ideia, tarefa ou referencia" />
        <button className="btn-primary shrink-0" disabled={add.isPending}><Plus size={14} />Adicionar</button>
      </form>
      <section className="panel divide-y divide-bg-border">
        {query.data?.length === 0 && <Empty>Inbox vazio.</Empty>}
        {query.data?.map((item) => (
          <div key={item.id} className="flex items-center gap-3 p-3">
            <div className="min-w-0 flex-1">
              <div className="text-sm">{item.content}</div>
              <div className="mt-1 text-2xs text-fg-dim">{item.kind} - {new Date(item.created_at).toLocaleString('pt-BR')}</div>
            </div>
            <button className="btn-ghost" title="Arquivar" onClick={() => archive.mutate(item.id)}><Archive size={14} /></button>
          </div>
        ))}
      </section>
    </Page>
  );
}

export function CommitmentsView() {
  const [title, setTitle] = useState('');
  const [due, setDue] = useState('');
  const queryClient = useQueryClient();
  const toast = useToast();
  const query = useQuery({ queryKey: ['commitments'], queryFn: () => fetchCommitments() });
  const refresh = () => { queryClient.invalidateQueries({ queryKey: ['commitments'] }); queryClient.invalidateQueries({ queryKey: ['today'] }); };
  const add = useMutation({
    mutationFn: () => createCommitment({ title: title.trim(), due_date: due ? new Date(due).toISOString() : undefined }),
    onSuccess: () => { setTitle(''); setDue(''); refresh(); },
    onError: (error: Error) => toast.push({ kind: 'error', title: 'Erro ao salvar', description: error.message }),
  });
  const complete = useMutation({ mutationFn: completeCommitment, onSuccess: refresh });
  const skip = useMutation({ mutationFn: (id: string) => skipCommitment(id, 'Adiado pela interface'), onSuccess: refresh });
  return (
    <Page title="Compromissos">
      <form className="panel grid gap-2 p-3 sm:grid-cols-[1fr_220px_auto]" onSubmit={(event) => { event.preventDefault(); if (title.trim()) add.mutate(); }}>
        <input className="input" value={title} onChange={(event) => setTitle(event.target.value)} placeholder="Novo compromisso" />
        <input className="input" type="datetime-local" value={due} onChange={(event) => setDue(event.target.value)} />
        <button className="btn-primary"><Plus size={14} />Adicionar</button>
      </form>
      <section className="panel divide-y divide-bg-border">
        {query.data?.length === 0 && <Empty>Nenhum compromisso ativo.</Empty>}
        {query.data?.map((item) => (
          <div key={item.id} className="flex flex-wrap items-center gap-3 p-3">
            <div className="min-w-0 flex-1"><div className="text-sm">{item.title}</div><div className="text-xs text-fg-dim">{item.due_date ? new Date(item.due_date).toLocaleString('pt-BR') : 'Sem prazo'}</div></div>
            <button className="btn-ghost" title="Concluir" onClick={() => complete.mutate(item.id)}><Check size={14} /></button>
            <button className="btn-outline text-xs" onClick={() => skip.mutate(item.id)}>Adiar</button>
          </div>
        ))}
      </section>
    </Page>
  );
}

export function IdeasView() {
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const queryClient = useQueryClient();
  const query = useQuery({ queryKey: ['ideas'], queryFn: () => fetchIdeas() });
  const add = useMutation({ mutationFn: () => createIdea({ title: title.trim(), description: description || undefined }), onSuccess: () => { setTitle(''); setDescription(''); queryClient.invalidateQueries({ queryKey: ['ideas'] }); queryClient.invalidateQueries({ queryKey: ['today'] }); } });
  const update = useMutation({ mutationFn: ({ id, stage }: { id: string; stage: string }) => updateIdea(id, { stage }), onSuccess: () => queryClient.invalidateQueries({ queryKey: ['ideas'] }) });
  return (
    <Page title="Ideias">
      <form className="panel grid gap-2 p-3" onSubmit={(event) => { event.preventDefault(); if (title.trim()) add.mutate(); }}>
        <input className="input" value={title} onChange={(event) => setTitle(event.target.value)} placeholder="Titulo da ideia" />
        <textarea className="input min-h-20" value={description} onChange={(event) => setDescription(event.target.value)} placeholder="Descricao opcional" />
        <button className="btn-primary justify-self-end"><Plus size={14} />Adicionar ideia</button>
      </form>
      <div className="grid gap-3 md:grid-cols-2">
        {query.data?.map((idea) => (
          <article key={idea.id} className="panel space-y-3 p-4">
            <div><h2 className="text-sm font-semibold">{idea.title}</h2><p className="mt-1 text-xs text-fg-muted">{idea.description}</p></div>
            <div className="flex items-center justify-between gap-2">
              <span className="badge-muted">{idea.stage}</span>
              <select className="input max-w-40" value={idea.stage} onChange={(event) => update.mutate({ id: idea.id, stage: event.target.value })}>
                <option value="seed">Semente</option><option value="validating">Validando</option><option value="executing">Em execucao</option><option value="archived">Arquivada</option>
              </select>
            </div>
          </article>
        ))}
      </div>
      {query.data?.length === 0 && <Empty>Nenhuma ideia cadastrada.</Empty>}
    </Page>
  );
}

export function LearningView() {
  const [title, setTitle] = useState('');
  const [minutes, setMinutes] = useState('');
  const [progress, setProgress] = useState<Record<string, string>>({});
  const queryClient = useQueryClient();
  const query = useQuery({ queryKey: ['learning-plans'], queryFn: fetchLearningPlans });
  const add = useMutation({ mutationFn: () => createLearningPlan({ title: title.trim(), total_minutes_planned: minutes ? Number(minutes) : undefined }), onSuccess: () => { setTitle(''); setMinutes(''); queryClient.invalidateQueries({ queryKey: ['learning-plans'] }); } });
  const addProgress = useMutation({ mutationFn: ({ id, value }: { id: string; value: number }) => addLearningProgress(id, value), onSuccess: () => queryClient.invalidateQueries({ queryKey: ['learning-plans'] }) });
  return (
    <Page title="Learning">
      <form className="panel grid gap-2 p-3 sm:grid-cols-[1fr_180px_auto]" onSubmit={(event) => { event.preventDefault(); if (title.trim()) add.mutate(); }}>
        <input className="input" value={title} onChange={(event) => setTitle(event.target.value)} placeholder="Novo plano de estudo" />
        <input className="input" type="number" min="1" value={minutes} onChange={(event) => setMinutes(event.target.value)} placeholder="Minutos planejados" />
        <button className="btn-primary"><Plus size={14} />Criar plano</button>
      </form>
      <div className="grid gap-3 md:grid-cols-2">
        {query.data?.map((plan) => {
          const percent = plan.total_minutes_planned ? Math.min(100, plan.minutes_completed / plan.total_minutes_planned * 100) : 0;
          return <article key={plan.id} className="panel space-y-3 p-4">
            <div className="flex items-start justify-between"><div><h2 className="text-sm font-semibold">{plan.title}</h2><p className="text-xs text-fg-dim">{plan.objective || plan.description || plan.current_stage}</p></div><Clock3 size={16} className="text-fg-dim" /></div>
            <div><div className="mb-1 flex justify-between text-xs text-fg-muted"><span>{plan.minutes_completed} min</span><span>{plan.total_minutes_planned ? `${Math.round(percent)}%` : 'Sem meta'}</span></div><div className="h-1.5 rounded bg-bg-hover"><div className="h-full rounded bg-accent" style={{ width: `${percent}%` }} /></div></div>
            <form className="flex gap-2" onSubmit={(event) => { event.preventDefault(); const value = Number(progress[plan.id]); if (value > 0) { addProgress.mutate({ id: plan.id, value }); setProgress((items) => ({ ...items, [plan.id]: '' })); } }}>
              <input className="input" type="number" min="1" value={progress[plan.id] || ''} onChange={(event) => setProgress((items) => ({ ...items, [plan.id]: event.target.value }))} placeholder="Minutos estudados" />
              <button className="btn-outline shrink-0">Registrar</button>
            </form>
          </article>;
        })}
      </div>
      {query.data?.length === 0 && <Empty>Nenhum plano de estudo cadastrado.</Empty>}
    </Page>
  );
}

export function FinanceView() {
  const [amount, setAmount] = useState('');
  const [kind, setKind] = useState('expense');
  const [category, setCategory] = useState('');
  const [description, setDescription] = useState('');
  const queryClient = useQueryClient();
  const transactions = useQuery({ queryKey: ['transactions'], queryFn: fetchTransactions });
  const summary = useQuery({ queryKey: ['finance-summary'], queryFn: () => fetchFinanceSummary() });
  const add = useMutation({ mutationFn: () => createTransaction({ amount: Number(amount), kind, category: category || undefined, description: description || undefined }), onSuccess: () => { setAmount(''); setCategory(''); setDescription(''); queryClient.invalidateQueries({ queryKey: ['transactions'] }); queryClient.invalidateQueries({ queryKey: ['finance-summary'] }); } });
  return (
    <Page title="Financas">
      <div className="grid gap-3 sm:grid-cols-3">
        <FinanceCard label="Renda" amount={summary.data?.total_income || 0} />
        <FinanceCard label="Despesas" amount={summary.data?.total_expense || 0} />
        <FinanceCard label="Saldo" amount={(summary.data?.total_income || 0) - (summary.data?.total_expense || 0)} />
      </div>
      <form className="panel grid gap-2 p-3 sm:grid-cols-2 lg:grid-cols-5" onSubmit={(event) => { event.preventDefault(); if (Number(amount) > 0) add.mutate(); }}>
        <input className="input" type="number" min="0.01" step="0.01" value={amount} onChange={(event) => setAmount(event.target.value)} placeholder="Valor" />
        <select className="input" value={kind} onChange={(event) => setKind(event.target.value)}><option value="expense">Despesa</option><option value="income">Renda</option></select>
        <input className="input" value={category} onChange={(event) => setCategory(event.target.value)} placeholder="Categoria" />
        <input className="input" value={description} onChange={(event) => setDescription(event.target.value)} placeholder="Descricao" />
        <button className="btn-primary"><Plus size={14} />Registrar</button>
      </form>
      <section className="panel divide-y divide-bg-border">
        {transactions.data?.length === 0 && <Empty>Nenhuma transacao registrada.</Empty>}
        {transactions.data?.map((item) => (
          <div key={item.id} className="flex items-center gap-3 p-3">
            <Wallet size={15} className="text-fg-dim" />
            <div className="min-w-0 flex-1"><div className="text-sm">{item.description || item.category || item.kind}</div><div className="text-2xs text-fg-dim">{item.category || 'Sem categoria'} - {new Date(item.occurred_at).toLocaleDateString('pt-BR')}</div></div>
            <span className={item.kind === 'income' ? 'text-state-success' : 'text-fg-base'}>{item.kind === 'income' ? '+' : '-'}R$ {Number(item.amount).toFixed(2)}</span>
          </div>
        ))}
      </section>
    </Page>
  );
}

function FinanceCard({ label, amount }: { label: string; amount: number }) {
  return <div className="panel p-4"><div className="text-xs text-fg-dim">{label}</div><div className="mt-1 text-lg font-semibold">R$ {amount.toFixed(2)}</div></div>;
}

export function AlarmsView() {
  const [when, setWhen] = useState('');
  const [label, setLabel] = useState('');
  const queryClient = useQueryClient();
  const toast = useToast();
  const alarms = useQuery({ queryKey: ['alarms'], queryFn: fetchPersistentAlarms, refetchInterval: 5000 });
  const refresh = () => { queryClient.invalidateQueries({ queryKey: ['alarms'] }); queryClient.invalidateQueries({ queryKey: ['alarms-pending'] }); };
  const add = useMutation({ mutationFn: () => createPersistentAlarm(new Date(when).toISOString(), label || undefined), onSuccess: () => { setWhen(''); setLabel(''); refresh(); }, onError: (error: Error) => toast.push({ kind: 'error', title: 'Erro ao criar alarme', description: error.message }) });
  const complete = useMutation({ mutationFn: completePersistentAlarm, onSuccess: refresh });
  return (
    <Page title="Alarmes">
      <form className="panel grid gap-2 p-3 sm:grid-cols-[220px_1fr_auto]" onSubmit={(event) => { event.preventDefault(); if (when) add.mutate(); }}>
        <input className="input" type="datetime-local" value={when} onChange={(event) => setWhen(event.target.value)} required />
        <input className="input" value={label} onChange={(event) => setLabel(event.target.value)} placeholder="Nome do alarme" />
        <button className="btn-primary"><Plus size={14} />Criar alarme</button>
      </form>
      <section className="panel divide-y divide-bg-border">
        {alarms.data?.alarms.length === 0 && <Empty>Nenhum alarme cadastrado.</Empty>}
        {alarms.data?.alarms.map((alarm) => (
          <div key={alarm.id} className="flex items-center gap-3 p-3">
            <Clock3 size={15} className="text-fg-dim" />
            <div className="min-w-0 flex-1"><div className="text-sm">{alarm.label || 'Alarme'}</div><div className="text-xs text-fg-dim">{new Date(alarm.time).toLocaleString('pt-BR')} - {alarm.completed_at ? 'Concluido' : alarm.skipped_at ? 'Encerrado' : `${alarm.attempts}/${alarm.max_attempts} tentativas`}</div></div>
            {!alarm.completed_at && !alarm.skipped_at && <button className="btn-outline" onClick={() => complete.mutate(alarm.id)}>Concluir</button>}
          </div>
        ))}
      </section>
    </Page>
  );
}

export function AlarmMonitor() {
  const queryClient = useQueryClient();
  const pending = useQuery({ queryKey: ['alarms-pending'], queryFn: fetchPendingAlarms, refetchInterval: 2000 });
  const complete = useMutation({
    mutationFn: completePersistentAlarm,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['alarms'] });
      queryClient.invalidateQueries({ queryKey: ['alarms-pending'] });
    },
  });
  const alarm = pending.data?.alarms[0];
  return alarm ? <AlarmOverlay alarm={alarm} onComplete={() => complete.mutate(alarm.id)} /> : null;
}

function AlarmOverlay({ alarm, onComplete }: { alarm: { label: string | null; time: string }; onComplete: () => void }) {
  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/95 p-6 text-center" role="alertdialog" aria-modal="true" aria-label="Alarme disparado">
      <div className="space-y-6">
        <Clock3 size={56} className="mx-auto text-accent-soft" />
        <h2 className="text-3xl font-semibold">{alarm.label || 'Alarme'}</h2>
        <p className="text-fg-muted">Alarme disparado as {new Date(alarm.time).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}</p>
        <button className="btn-primary px-8 py-3 text-base" onClick={onComplete}>Confirmar e parar</button>
      </div>
    </div>
  );
}
