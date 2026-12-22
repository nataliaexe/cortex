import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ExternalLink, FileSpreadsheet, FileText, Image as ImageIcon, Network, Plus, RotateCcw, Trash2 } from 'lucide-react';
import {
  createCard,
  createContact,
  createLabEntry,
  createOpportunity,
  createWatch,
  deleteAnswer,
  deleteWatch,
  fetchAnswers,
  fetchContacts,
  fetchDecks,
  fetchDueCards,
  fetchFiles,
  fetchInteractions,
  fetchLab,
  fetchOpportunities,
  fetchWatches,
  fileUrl,
  logContact,
  patchOpportunity,
  reviewCard,
  saveAnswer,
} from '@/lib/api';
import type { Contact, Flashcard, GeneratedFile } from '@/lib/api';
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

function Hint({ children }: { children: React.ReactNode }) {
  return <p className="text-xs text-fg-dim">{children}</p>;
}

const fmtDate = (iso: string | null) => (iso ? new Date(iso.length === 10 ? `${iso}T12:00:00` : iso).toLocaleDateString('pt-BR') : '');

function daysUntil(iso: string): number {
  const target = new Date(`${iso.slice(0, 10)}T12:00:00`);
  const today = new Date();
  today.setHours(12, 0, 0, 0);
  return Math.round((target.getTime() - today.getTime()) / 86_400_000);
}

function useErrorToast() {
  const toast = useToast();
  return (error: Error) => toast.push({ kind: 'error', title: 'Erro', description: error.message });
}

// ---------------------------------------------------------------- contatos

export function ContactsView() {
  const queryClient = useQueryClient();
  const onError = useErrorToast();
  const query = useQuery({ queryKey: ['contacts'], queryFn: fetchContacts });
  const [form, setForm] = useState({ name: '', organization: '', context: '' });
  const [open, setOpen] = useState<string | null>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['contacts'] });
  const add = useMutation({
    mutationFn: () => createContact({ name: form.name.trim(), organization: form.organization || null, context: form.context || null }),
    onSuccess: () => { setForm({ name: '', organization: '', context: '' }); refresh(); },
    onError,
  });

  return (
    <Page title="Contatos">
      <form className="panel grid gap-2 p-3 sm:grid-cols-[1fr_1fr_1fr_auto]" onSubmit={(e) => { e.preventDefault(); if (form.name.trim()) add.mutate(); }}>
        <input className="input" placeholder="Nome" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        <input className="input" placeholder="Organizacao" value={form.organization} onChange={(e) => setForm({ ...form, organization: e.target.value })} />
        <input className="input" placeholder="Onde se conheceram" value={form.context} onChange={(e) => setForm({ ...form, context: e.target.value })} />
        <button className="btn-primary"><Plus size={14} />Adicionar</button>
      </form>
      <Hint>Dica: pelo chat ou Telegram, "conheci a Leila do CNPEM, marcar reuniao em 3 semanas" ja cadastra e agenda o follow-up.</Hint>
      {query.data && query.data.followups > 0 && (
        <div className="panel border-accent/50 p-3 text-sm">⚑ {query.data.followups} contato(s) precisando de follow-up</div>
      )}
      <section className="panel divide-y divide-bg-border">
        {query.data?.contacts.length === 0 && <Empty>Nenhum contato ainda.</Empty>}
        {query.data?.contacts.map((c) => (
          <ContactRow key={c.id} contact={c} open={open === c.id} onToggle={() => setOpen(open === c.id ? null : c.id)} onChanged={refresh} />
        ))}
      </section>
    </Page>
  );
}

function ContactRow({ contact, open, onToggle, onChanged }: { contact: Contact; open: boolean; onToggle: () => void; onChanged: () => void }) {
  const onError = useErrorToast();
  const [summary, setSummary] = useState('');
  const [direction, setDirection] = useState('sent');
  const history = useQuery({ queryKey: ['interactions', contact.id], queryFn: () => fetchInteractions(contact.id), enabled: open });
  const log = useMutation({
    mutationFn: () => logContact(contact.id, { summary: summary.trim(), direction }),
    onSuccess: () => { setSummary(''); history.refetch(); onChanged(); },
    onError,
  });
  return (
    <div className="p-3">
      <button className="flex w-full items-start gap-3 text-left" onClick={onToggle}>
        <div className="min-w-0 flex-1">
          <div className="text-sm font-medium">{contact.name}{contact.organization && <span className="font-normal text-fg-dim"> · {contact.organization}</span>}</div>
          <div className="mt-0.5 text-xs text-fg-dim">
            {contact.next_step && <>Proximo: {contact.next_step}{contact.next_step_due && ` (${fmtDate(contact.next_step_due)})`} · </>}
            {contact.awaiting_reply_since ? `esperando resposta desde ${fmtDate(contact.awaiting_reply_since)}` : contact.last_contact_at ? `ultimo contato ${fmtDate(contact.last_contact_at)}` : 'sem interacoes'}
          </div>
          {contact.followup_reasons.length > 0 && <div className="mt-1 text-xs text-accent-soft">⚑ {contact.followup_reasons.join('; ')}</div>}
        </div>
      </button>
      {open && (
        <div className="mt-3 space-y-2 border-t border-bg-border pt-3">
          {contact.context && <div className="text-xs text-fg-dim">Onde conheceu: {contact.context}</div>}
          <form className="grid gap-2 sm:grid-cols-[1fr_150px_auto]" onSubmit={(e) => { e.preventDefault(); if (summary.trim()) log.mutate(); }}>
            <input className="input" placeholder="O que aconteceu?" value={summary} onChange={(e) => setSummary(e.target.value)} />
            <select className="input" value={direction} onChange={(e) => setDirection(e.target.value)}>
              <option value="sent">Eu mandei</option>
              <option value="received">Respondeu</option>
              <option value="meeting">Conversamos</option>
              <option value="note">Nota</option>
            </select>
            <button className="btn-outline">Registrar</button>
          </form>
          {history.data?.map((i) => (
            <div key={i.id} className="text-xs"><span className="text-fg-dim">{fmtDate(i.occurred_at)} [{i.direction}]</span> {i.summary}</div>
          ))}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- radar

export function RadarView() {
  const queryClient = useQueryClient();
  const onError = useErrorToast();
  const [status, setStatus] = useState('open');
  const opps = useQuery({ queryKey: ['opportunities', status], queryFn: () => fetchOpportunities(status) });
  const watches = useQuery({ queryKey: ['watches'], queryFn: fetchWatches });
  const [opp, setOpp] = useState({ title: '', organization: '', deadline: '' });
  const [watch, setWatch] = useState({ name: '', url: '' });
  const refreshOpps = () => queryClient.invalidateQueries({ queryKey: ['opportunities'] });
  const addOpp = useMutation({
    mutationFn: () => createOpportunity({ title: opp.title.trim(), organization: opp.organization || null, deadline: opp.deadline || null }),
    onSuccess: () => { setOpp({ title: '', organization: '', deadline: '' }); refreshOpps(); },
    onError,
  });
  const setOppStatus = useMutation({ mutationFn: ({ id, s }: { id: string; s: string }) => patchOpportunity(id, { status: s }), onSuccess: refreshOpps, onError });
  const addWatch = useMutation({
    mutationFn: () => createWatch({ name: watch.name.trim(), url: watch.url.trim() }),
    onSuccess: () => { setWatch({ name: '', url: '' }); queryClient.invalidateQueries({ queryKey: ['watches'] }); },
    onError,
  });
  const removeWatch = useMutation({ mutationFn: deleteWatch, onSuccess: () => queryClient.invalidateQueries({ queryKey: ['watches'] }) });

  return (
    <Page title="Radar de oportunidades">
      <form className="panel grid gap-2 p-3 sm:grid-cols-[1fr_1fr_170px_auto]" onSubmit={(e) => { e.preventDefault(); if (opp.title.trim()) addOpp.mutate(); }}>
        <input className="input" placeholder="Oportunidade (edital, bolsa...)" value={opp.title} onChange={(e) => setOpp({ ...opp, title: e.target.value })} />
        <input className="input" placeholder="Organizacao" value={opp.organization} onChange={(e) => setOpp({ ...opp, organization: e.target.value })} />
        <input className="input" type="date" value={opp.deadline} onChange={(e) => setOpp({ ...opp, deadline: e.target.value })} />
        <button className="btn-primary"><Plus size={14} />Adicionar</button>
      </form>
      <Hint>Peca no chat "escaneia meus emails atras de editais" para extrair oportunidades das newsletters. Lembretes chegam 14, 7 e 2 dias antes do prazo.</Hint>
      <div className="flex gap-1 text-xs">
        {[['open', 'Abertas'], ['applied', 'Inscrita'], ['dismissed', 'Descartadas'], ['all', 'Todas']].map(([id, label]) => (
          <button key={id} onClick={() => setStatus(id)} className={status === id ? 'btn-primary px-2 py-1' : 'btn-outline px-2 py-1'}>{label}</button>
        ))}
      </div>
      <section className="panel divide-y divide-bg-border">
        {opps.data?.length === 0 && <Empty>Nenhuma oportunidade aqui.</Empty>}
        {opps.data?.map((o) => {
          const days = o.deadline ? daysUntil(o.deadline) : null;
          return (
            <div key={o.id} className="flex flex-wrap items-start gap-3 p-3">
              <div className="min-w-0 flex-1">
                <div className="text-sm font-medium">
                  {o.url ? <a href={o.url} target="_blank" rel="noreferrer" className="hover:underline">{o.title}</a> : o.title}
                  {o.organization && <span className="font-normal text-fg-dim"> · {o.organization}</span>}
                </div>
                {o.deadline && (
                  <div className={`text-xs ${days !== null && days <= 7 && days >= 0 ? 'text-accent-soft' : 'text-fg-dim'}`}>
                    Prazo {fmtDate(o.deadline)} {days !== null && (days < 0 ? '(encerrado)' : days === 0 ? '(HOJE)' : days === 1 ? '(amanha)' : `(${days} dias)`)}
                  </div>
                )}
                {o.offer && <div className="mt-1 text-xs">Oferece: {o.offer}</div>}
                {o.requirements && <div className="text-xs text-fg-dim">Requisitos: {o.requirements}</div>}
              </div>
              {o.status === 'open' ? (
                <div className="flex gap-1">
                  <button className="btn-outline text-xs" onClick={() => setOppStatus.mutate({ id: o.id, s: 'applied' })}>Me inscrevi</button>
                  <button className="btn-ghost text-xs" onClick={() => setOppStatus.mutate({ id: o.id, s: 'dismissed' })}>Descartar</button>
                </div>
              ) : (
                <button className="btn-ghost text-xs" title="Reabrir" onClick={() => setOppStatus.mutate({ id: o.id, s: 'open' })}><RotateCcw size={13} /></button>
              )}
            </div>
          );
        })}
      </section>

      <h2 className="pt-2 text-sm font-semibold">Paginas vigiadas</h2>
      <form className="panel grid gap-2 p-3 sm:grid-cols-[200px_1fr_auto]" onSubmit={(e) => { e.preventDefault(); if (watch.name.trim() && watch.url.trim()) addWatch.mutate(); }}>
        <input className="input" placeholder="Programa" value={watch.name} onChange={(e) => setWatch({ ...watch, name: e.target.value })} />
        <input className="input" placeholder="https://... (pagina de inscricoes)" value={watch.url} onChange={(e) => setWatch({ ...watch, url: e.target.value })} />
        <button className="btn-outline" disabled={addWatch.isPending}>{addWatch.isPending ? 'Baixando...' : 'Vigiar'}</button>
      </form>
      <section className="panel divide-y divide-bg-border">
        {watches.data?.length === 0 && <Empty>Nenhuma pagina vigiada.</Empty>}
        {watches.data?.map((w) => (
          <div key={w.id} className="flex items-center gap-3 p-3 text-sm">
            <div className="min-w-0 flex-1">
              <a href={w.url} target="_blank" rel="noreferrer" className="hover:underline">{w.name}</a>
              <div className="truncate text-xs text-fg-dim">
                {w.last_changed_at ? `mudou em ${fmtDate(w.last_changed_at)}` : 'sem mudancas'}
                {w.last_checked_at && ` · checado ${fmtDate(w.last_checked_at)}`}
                {w.last_error && ` · erro: ${w.last_error}`}
              </div>
            </div>
            <button className="btn-ghost" title="Parar de vigiar" onClick={() => removeWatch.mutate(w.id)}><Trash2 size={13} /></button>
          </div>
        ))}
      </section>
    </Page>
  );
}

// ---------------------------------------------------------------- candidaturas

export function ApplicationsView() {
  const queryClient = useQueryClient();
  const onError = useErrorToast();
  const query = useQuery({ queryKey: ['answers'], queryFn: fetchAnswers });
  const [form, setForm] = useState({ title: '', category: 'historia', content: '' });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['answers'] });
  const save = useMutation({
    mutationFn: () => saveAnswer({ title: form.title.trim(), category: form.category, content: form.content.trim() }),
    onSuccess: () => { setForm({ title: '', category: form.category, content: '' }); refresh(); },
    onError,
  });
  const remove = useMutation({ mutationFn: deleteAnswer, onSuccess: refresh });
  const words = form.content.trim() ? form.content.trim().split(/\s+/).length : 0;

  return (
    <Page title="Banco de candidaturas">
      <form className="panel space-y-2 p-3" onSubmit={(e) => { e.preventDefault(); if (form.title.trim() && form.content.trim()) save.mutate(); }}>
        <div className="grid gap-2 sm:grid-cols-[1fr_180px]">
          <input className="input" placeholder="Titulo (ex: minha historia, one-liner, projeto)" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
          <select className="input" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>
            {['historia', 'one-liner', 'projeto', 'motivacao', 'conquistas', 'desafio', 'futuro', 'outro'].map((c) => <option key={c}>{c}</option>)}
          </select>
        </div>
        <textarea className="input min-h-[120px]" placeholder="Seu texto, do jeito que voce escreveria" value={form.content} onChange={(e) => setForm({ ...form, content: e.target.value })} />
        <div className="flex items-center justify-between">
          <span className="text-xs text-fg-dim">{words} palavras · mesmo titulo substitui a versao anterior</span>
          <button className="btn-primary"><Plus size={14} />Guardar</button>
        </div>
      </form>
      <Hint>Para um formulario novo, peca no chat: "escreve a resposta pra pergunta 'Why you?' do Thiel em 150 palavras". Ele usa so os fatos guardados aqui.</Hint>
      <section className="panel divide-y divide-bg-border">
        {query.data?.snippets.length === 0 && <Empty>Nenhuma resposta guardada.</Empty>}
        {query.data?.snippets.map((s) => (
          <details key={s.id} className="p-3">
            <summary className="flex cursor-pointer items-center gap-2 text-sm">
              <span className="flex-1 font-medium">{s.title}</span>
              <span className="text-xs text-fg-dim">{s.category} · {s.content.split(/\s+/).length} palavras</span>
              <button className="btn-ghost" title="Apagar" onClick={(e) => { e.preventDefault(); remove.mutate(s.title); }}><Trash2 size={13} /></button>
            </summary>
            <p className="mt-2 whitespace-pre-wrap text-sm text-fg-muted">{s.content}</p>
          </details>
        ))}
      </section>
      {query.data && query.data.drafts.length > 0 && (
        <>
          <h2 className="pt-2 text-sm font-semibold">Rascunhos gerados</h2>
          <section className="panel divide-y divide-bg-border">
            {query.data.drafts.map((d) => (
              <details key={d.id} className="p-3">
                <summary className="cursor-pointer text-sm"><span className="font-medium">{d.program}</span> <span className="text-fg-dim">· {d.question}</span></summary>
                <p className="mt-2 whitespace-pre-wrap text-sm text-fg-muted">{d.answer}</p>
              </details>
            ))}
          </section>
        </>
      )}
    </Page>
  );
}

// ---------------------------------------------------------------- diario

export function LabView() {
  const queryClient = useQueryClient();
  const onError = useErrorToast();
  const query = useQuery({ queryKey: ['lab'], queryFn: fetchLab });
  const [form, setForm] = useState({ project: '', tested: '', result: '', next_step: '' });
  const add = useMutation({
    mutationFn: () => createLabEntry({ project: form.project.trim(), tested: form.tested.trim(), result: form.result || undefined, next_step: form.next_step || undefined }),
    onSuccess: () => { setForm({ project: form.project, tested: '', result: '', next_step: '' }); queryClient.invalidateQueries({ queryKey: ['lab'] }); },
    onError,
  });
  return (
    <Page title="Diario de pesquisa">
      <form className="panel space-y-2 p-3" onSubmit={(e) => { e.preventDefault(); if (form.project.trim() && form.tested.trim()) add.mutate(); }}>
        <input className="input" list="lab-projects" placeholder="Projeto / prototipo" value={form.project} onChange={(e) => setForm({ ...form, project: e.target.value })} />
        <datalist id="lab-projects">{query.data?.projects.map((p) => <option key={p} value={p} />)}</datalist>
        <input className="input" placeholder="O que voce testou?" value={form.tested} onChange={(e) => setForm({ ...form, tested: e.target.value })} />
        <div className="grid gap-2 sm:grid-cols-2">
          <input className="input" placeholder="Resultado" value={form.result} onChange={(e) => setForm({ ...form, result: e.target.value })} />
          <input className="input" placeholder="Proximo passo" value={form.next_step} onChange={(e) => setForm({ ...form, next_step: e.target.value })} />
        </div>
        <div className="flex justify-end"><button className="btn-primary"><Plus size={14} />Registrar</button></div>
      </form>
      <Hint>No chat: "gera o post semanal" ou "gera a atualizacao para meus contatos" a partir deste diario.</Hint>
      <section className="panel divide-y divide-bg-border">
        {query.data?.entries.length === 0 && <Empty>Nenhum experimento registrado.</Empty>}
        {query.data?.entries.map((e) => (
          <div key={e.id} className="p-3 text-sm">
            <div><span className="text-xs text-fg-dim">{fmtDate(e.created_at)} · {e.project}</span></div>
            <div className="mt-0.5">{e.tested}</div>
            {e.result && <div className="text-xs text-fg-muted">Resultado: {e.result}</div>}
            {e.next_step && <div className="text-xs text-accent-soft">Proximo: {e.next_step}</div>}
          </div>
        ))}
      </section>
    </Page>
  );
}

// ---------------------------------------------------------------- flashcards

export function FlashcardsView() {
  const queryClient = useQueryClient();
  const onError = useErrorToast();
  const [deck, setDeck] = useState<string | undefined>();
  const [studying, setStudying] = useState(false);
  const decks = useQuery({ queryKey: ['decks'], queryFn: fetchDecks });
  const due = useQuery({ queryKey: ['due-cards', deck], queryFn: () => fetchDueCards(deck), enabled: studying });
  const [form, setForm] = useState({ deck: '', front: '', back: '' });
  const add = useMutation({
    mutationFn: () => createCard({ deck: form.deck.trim(), front: form.front.trim(), back: form.back.trim() }),
    onSuccess: () => { setForm({ deck: form.deck, front: '', back: '' }); queryClient.invalidateQueries({ queryKey: ['decks'] }); },
    onError,
  });

  if (studying) {
    return (
      <Page title={`Estudando${deck ? `: ${deck}` : ''}`}>
        <StudySession
          cards={due.data ?? []}
          loading={due.isLoading}
          onExit={() => { setStudying(false); queryClient.invalidateQueries({ queryKey: ['decks'] }); }}
        />
      </Page>
    );
  }

  return (
    <Page title="Flashcards">
      <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {decks.data?.length === 0 && <div className="panel col-span-full"><Empty>Nenhum baralho. Peca no chat: "gera 10 questoes de ENEM sobre funcoes".</Empty></div>}
        {decks.data?.map((d) => (
          <div key={d.deck} className="panel p-4">
            <div className="font-medium">{d.deck}</div>
            <div className="mt-1 text-xs text-fg-dim">{d.total} cartoes · {d.new} novos · {d.lapses} erros</div>
            <button
              className="btn-primary mt-3 w-full justify-center text-sm disabled:opacity-40"
              disabled={!d.due}
              onClick={() => { setDeck(d.deck); setStudying(true); }}
            >
              {d.due ? `Estudar ${d.due} para hoje` : 'Nada para hoje'}
            </button>
          </div>
        ))}
      </section>
      {decks.data && decks.data.some((d) => d.due) && (
        <button className="btn-outline" onClick={() => { setDeck(undefined); setStudying(true); }}>Estudar todos os baralhos</button>
      )}
      <Hint>Gere questoes no chat ou Telegram: "gera 10 questoes de SAT math", "gera questoes parecidas com as que eu errei". No celular, /estudar.</Hint>
      <form className="panel space-y-2 p-3" onSubmit={(e) => { e.preventDefault(); if (form.deck.trim() && form.front.trim() && form.back.trim()) add.mutate(); }}>
        <div className="text-sm font-medium">Novo cartao</div>
        <input className="input" list="deck-names" placeholder="Baralho" value={form.deck} onChange={(e) => setForm({ ...form, deck: e.target.value })} />
        <datalist id="deck-names">{decks.data?.map((d) => <option key={d.deck} value={d.deck} />)}</datalist>
        <textarea className="input min-h-[60px]" placeholder="Frente (pergunta)" value={form.front} onChange={(e) => setForm({ ...form, front: e.target.value })} />
        <textarea className="input min-h-[60px]" placeholder="Verso (resposta)" value={form.back} onChange={(e) => setForm({ ...form, back: e.target.value })} />
        <div className="flex justify-end"><button className="btn-primary"><Plus size={14} />Criar</button></div>
      </form>
    </Page>
  );
}

const GRADE_BUTTONS = [
  { grade: 1, label: 'Errei', key: '1' },
  { grade: 2, label: 'Dificil', key: '2' },
  { grade: 3, label: 'Bom', key: '3' },
  { grade: 4, label: 'Facil', key: '4' },
];

function StudySession({ cards, loading, onExit }: { cards: Flashcard[]; loading: boolean; onExit: () => void }) {
  const onError = useErrorToast();
  // fila local: a sessao nao recarrega a lista a cada resposta
  const queue = useMemo(() => cards, [cards]);
  const [index, setIndex] = useState(0);
  const [flipped, setFlipped] = useState(false);
  const [stats, setStats] = useState({ right: 0, wrong: 0 });
  const review = useMutation({
    mutationFn: ({ id, grade }: { id: string; grade: number }) => reviewCard(id, grade),
    onSuccess: (_card, { grade }) => {
      setStats((s) => (grade === 1 ? { ...s, wrong: s.wrong + 1 } : { ...s, right: s.right + 1 }));
      setFlipped(false);
      setIndex((i) => i + 1);
    },
    onError,
  });

  if (loading) return <Empty>Carregando...</Empty>;
  const card = queue[index];
  if (!card) {
    return (
      <div className="panel p-6 text-center">
        <div className="text-lg font-semibold">Sessao concluida 🎉</div>
        <div className="mt-1 text-sm text-fg-dim">{stats.right} acertos · {stats.wrong} erros (os errados voltam amanha)</div>
        <button className="btn-primary mt-4" onClick={onExit}>Voltar aos baralhos</button>
      </div>
    );
  }
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between text-xs text-fg-dim">
        <span>{index + 1} de {queue.length} · {card.deck}</span>
        <button className="btn-ghost text-xs" onClick={onExit}>Sair</button>
      </div>
      <button
        className="panel flex min-h-[220px] w-full flex-col items-center justify-center gap-4 p-6 text-center"
        onClick={() => setFlipped(true)}
      >
        <div className="whitespace-pre-wrap text-base">{card.front}</div>
        {flipped ? (
          <div className="w-full whitespace-pre-wrap border-t border-bg-border pt-4 text-sm text-accent-soft">{card.back}</div>
        ) : (
          <div className="text-xs text-fg-dim">clique para ver a resposta</div>
        )}
      </button>
      {flipped && (
        <div className="grid grid-cols-4 gap-2">
          {GRADE_BUTTONS.map((b) => (
            <button
              key={b.grade}
              className={b.grade === 1 ? 'btn-outline justify-center' : 'btn-primary justify-center'}
              disabled={review.isPending}
              onClick={() => review.mutate({ id: card.id, grade: b.grade })}
            >
              {b.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- arquivos

const FILE_ICONS: Record<string, typeof FileText> = { mapas: Network, planilhas: FileSpreadsheet, imagens: ImageIcon };

export function FilesView() {
  const query = useQuery({ queryKey: ['generated-files'], queryFn: fetchFiles, refetchInterval: 30_000 });
  const groups = useMemo(() => {
    const map = new Map<string, GeneratedFile[]>();
    for (const f of query.data ?? []) map.set(f.kind, [...(map.get(f.kind) ?? []), f]);
    return [...map.entries()];
  }, [query.data]);
  return (
    <Page title="Arquivos gerados">
      <Hint>Planners, mapas mentais, planilhas e imagens que o Cortex criou (pasta ~/cortex-arquivo). Peca no chat: "gera o planner da semana", "faz um mapa mental sobre...", "exporta minhas financas para excel".</Hint>
      {query.data?.length === 0 && <div className="panel"><Empty>Nenhum arquivo ainda.</Empty></div>}
      {groups.map(([kind, files]) => (
        <section key={kind} className="panel divide-y divide-bg-border">
          <div className="px-3 py-2 text-xs font-semibold uppercase tracking-wide text-fg-dim">{kind}</div>
          {files.map((f) => {
            const Icon = FILE_ICONS[kind] ?? FileText;
            const name = f.path.split('/').pop() ?? f.path;
            return (
              <a key={f.path} href={fileUrl(f.path)} target="_blank" rel="noreferrer" className="flex items-center gap-3 p-3 text-sm hover:bg-bg-hover">
                <Icon size={15} className="shrink-0 text-fg-dim" />
                <span className="min-w-0 flex-1 truncate">{name}</span>
                <span className="text-xs text-fg-dim">{new Date(f.modified * 1000).toLocaleString('pt-BR')}</span>
                <ExternalLink size={13} className="text-fg-dim" />
              </a>
            );
          })}
        </section>
      ))}
    </Page>
  );
}
