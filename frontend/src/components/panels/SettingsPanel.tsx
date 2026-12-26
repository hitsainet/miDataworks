// Origin: miWorkbench (Onegaishimas/miWorkbench) frontend/src/components/panels/SettingsPanel.tsx @ c829a2cc
// Mode: adapt (docs/REUSE.md). Kept: encrypted keys shown masked, Fetch models beside each URL.
// Changed (ADR-011, handoff section 4a): endpoints are stored by ROLE — classifier, judge,
// generation, embeddings — never as one list (miWorkbench's list once let a delete button remove the
// labeling model); the judge has a Use setting; generation and embeddings inherit the judge unless
// set; the operator name (C5); other apps in their own colours; agent access is display-only (P-08).
import { useEffect, useState } from 'react';
import { CheckCircle2, Link2, Server } from 'lucide-react';

import { Button } from '@/components/common/Button';
import { Spinner } from '@/components/common/Spinner';
import { ShortcutLevelControl } from '@/components/curation/ShortcutLevelControl';
import { PageHead } from '@/components/layout/PageHead';
import { RoleCapabilityLine } from '@/components/settings/RoleCapabilityLine';
import { RubricPicker } from '@/components/settings/RubricPicker';
import { TemplatePicker } from '@/components/settings/TemplatePicker';
import { AgentAccessCard } from '@/components/settings/AgentAccessCard';
import { CorrectionsCard } from '@/components/settings/CorrectionsCard';
import { EnvironmentCard } from '@/components/settings/EnvironmentCard';
import { ModelFamiliesCard } from '@/components/settings/ModelFamiliesCard';
import { priceText, priceWrite } from '@/components/settings/price';
import { SettingsPinCard } from '@/components/settings/SettingsPinCard';
import { APP_CHIP_CLASSES } from '@/config/brand';
import { useRefreshOnReturn } from '@/hooks/useRefreshOnReturn';
import type { PanelDef } from '@/config/panels';
import { useHealthStore } from '@/stores/healthStore';
import { useSettingsStore } from '@/stores/settingsStore';
import { navigate } from '@/utils/navigate';
import { urlOrigin } from '@/utils/urlOrigin';
import type { EndpointRole, EndpointRoleWrite, Role } from '@/types/api';

export const PROTOCOL_LABELS: Record<string, string> = {
  openai_scoring: 'OpenAI-compatible scoring (logprobs + allowed tokens)',
  tei_classification: 'Hugging Face text classification (TEI /predict)',
  plugin: 'Plugin',
  typesafe_systemone: "TypeSafe JEV API (System One, a choice question)",
  openai_chat: 'OpenAI-compatible chat completions',
  openai_embeddings: 'OpenAI-compatible embeddings',
  tei_embeddings: 'Text Embeddings Inference (TEI)',
};

const ROLE_PROTOCOLS: Record<Role, string[]> = {
  classifier: ['openai_scoring', 'tei_classification', 'plugin', 'typesafe_systemone'],
  judge: ['openai_chat'],
  generation: ['openai_chat'],
  embeddings: ['openai_embeddings', 'tei_embeddings'],
};

/** The roles whose label runs are costed (services/labeling/cost.py): a price is entered here. */
const PRICED_ROLES: Role[] = ['classifier', 'judge'];

const ROLE_TEXT: Record<Role, { title: string; hint: string }> = {
  classifier: { title: 'Classifier endpoint', hint: 'Returns a probability over a fixed set of labels, one forward pass per row. Fast and calibratable.' },
  judge: { title: 'Judge endpoint', hint: 'Writes a verdict and a rationale against a rubric. Needed for pairwise and stepwise labels.' },
  generation: { title: 'Generation endpoint', hint: 'Writes synthetic rows. Uses the judge endpoint unless you set one here.' },
  embeddings: { title: 'Embeddings endpoint', hint: 'Embeds rows for near-duplicate checks. Uses the judge endpoint unless you set one here.' },
};

export const ONE_MODEL_CALLOUT =
  'miServer serves one model at a time. With two roles on one miServer, their runs cannot overlap: the second one waits.';

const field = 'w-full rounded-control px-3 py-2.5 text-sm border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-slate-100';
const card = 'rounded-card border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-5';

function Field({ label, hint, children, htmlFor }: { label: string; hint?: string; children: React.ReactNode; htmlFor?: string }) {
  return (
    <div className="mb-4">
      <label htmlFor={htmlFor} className="block text-sm font-medium mb-1.5 text-slate-800 dark:text-slate-200">{label}</label>
      {children}
      {hint && <div className="text-xs mt-1 text-slate-500 dark:text-slate-400">{hint}</div>}
    </div>
  );
}

function toWrite(role: EndpointRole): EndpointRoleWrite {
  return {
    protocol: role.protocol,
    base_url: role.base_url,
    model_id: role.model_id,
    api_key: null,
    inherit_from_judge: role.inherit_from_judge,
    use_mode: role.use_mode,
  };
}

function RoleCard({ role }: { role: EndpointRole }) {
  const saveRole = useSettingsStore((s) => s.saveRole);
  const fetchModels = useSettingsStore((s) => s.fetchModels);
  const listing = useSettingsStore((s) => s.models[role.role]);
  const [draft, setDraft] = useState<EndpointRoleWrite>(() => toWrite(role));
  const [key, setKey] = useState('');
  // A new role from the store replaces the draft. Adjusted during render rather than in an effect,
  // so no frame renders the old draft against the new role (React: "storing information from
  // previous renders"; react-hooks/set-state-in-effect).
  // Only a CHANGE in what the server holds replaces the draft: a refresh that returns the same
  // values (the tab regaining focus) keeps the operator's unsaved edits, while a value changed
  // elsewhere, or by this card's own Save, is shown as stored.
  const serverKey = JSON.stringify(toWrite(role));
  const [draftFrom, setDraftFrom] = useState(serverKey);
  if (draftFrom !== serverKey) {
    setDraftFrom(serverKey);
    setDraft(toWrite(role));
  }
  // 017: the price per call. Before 2026-10-28 this card had no price field, so a price could be
  // set only through the API; the operator could not enter it here (the stored value stayed null).
  const storedPrice = role.price_per_call_usd === null || role.price_per_call_usd === undefined ? '' : priceText(role.price_per_call_usd);
  const [price, setPrice] = useState(storedPrice);
  const [priceFrom, setPriceFrom] = useState(storedPrice);
  if (priceFrom !== storedPrice) {
    setPriceFrom(storedPrice);
    setPrice(storedPrice);
  }
  const priced = PRICED_ROLES.includes(role.role);
  const text = ROLE_TEXT[role.role];
  // Keys are kept per server (feature 014): a key is sent only to the server it was entered for,
  // and moving the endpoint away and back brings it back.
  const deleteKey = useSettingsStore((s) => s.deleteKey);
  const storedKeys = role.stored_keys ?? [];
  const draftOrigin = urlOrigin(draft.base_url);
  const inUseOrigin = role.has_api_key ? (role.key_origin ?? null) : null;
  const moving = !key && draftOrigin !== urlOrigin(role.base_url);
  const keptForDraft = storedKeys.find((k) => k.origin === draftOrigin) ?? null;
  const inherits = (role.role === 'generation' || role.role === 'embeddings') && draft.inherit_from_judge;
  const delegated = role.role === 'judge' && draft.use_mode !== 'own';
  const id = (name: string) => `${role.role}-${name}`;

  return (
    <section className={card} aria-labelledby={id('title')} data-testid={`role-${role.role}`}>
      <h2 id={id('title')} className="font-semibold mb-1 text-slate-900 dark:text-slate-100">{text.title}</h2>
      <p className="text-xs mb-4 text-slate-500 dark:text-slate-400">{text.hint}</p>
      {role.role === 'judge' && (
        <Field label="Use" htmlFor={id('use')}>
          <select id={id('use')} className={field} value={draft.use_mode} onChange={(e) => setDraft({ ...draft, use_mode: e.target.value as EndpointRoleWrite['use_mode'] })}>
            <option value="own">Its own endpoint</option>
            <option value="same_as_classifier">Same as the classifier endpoint</option>
            <option value="none">None</option>
          </select>
        </Field>
      )}
      {(role.role === 'generation' || role.role === 'embeddings') && (
        <label className="flex items-center gap-2 mb-4 text-sm text-slate-700 dark:text-slate-300">
          <input type="checkbox" checked={draft.inherit_from_judge} onChange={(e) => setDraft({ ...draft, inherit_from_judge: e.target.checked })} />
          Use the judge endpoint
        </label>
      )}
      {!inherits && !delegated && (
        <>
          <Field label="Protocol" htmlFor={id('protocol')}>
            <select id={id('protocol')} className={field} value={draft.protocol ?? ''} onChange={(e) => setDraft({ ...draft, protocol: e.target.value || null })}>
              <option value="">Choose a protocol</option>
              {ROLE_PROTOCOLS[role.role].map((p) => <option key={p} value={p}>{PROTOCOL_LABELS[p]}</option>)}
            </select>
          </Field>
          {role.uses_previous_address && role.current_address && (
            <p className="text-xs text-amber-800 dark:text-amber-300" data-testid={`role-previous-address-${role.role}`}>
              This role still uses the old miServer address; re-point it to {role.current_address}.
            </p>
          )}
          <Field label="Endpoint URL" htmlFor={id('url')} hint="Fetch models lists what the server serves.">
            <div className="flex gap-2">
              <input id={id('url')} className={`${field} font-mono`} value={draft.base_url ?? ''} placeholder="http://k8s-miserver.hitsai.local/v1" onChange={(e) => setDraft({ ...draft, base_url: e.target.value })} />
              <Button variant="secondary" onClick={() => void fetchModels(role.role, draft.base_url ?? undefined)}>Fetch models</Button>
            </div>
          </Field>
          <Field label="Model" htmlFor={id('model')} hint={listing ? `${listing.models.length} model${listing.models.length === 1 ? '' : 's'} from ${listing.url}` : undefined}>
            {listing ? (
              <select id={id('model')} className={field} value={draft.model_id ?? ''} onChange={(e) => setDraft({ ...draft, model_id: e.target.value || null })}>
                <option value="">Choose a model</option>
                {listing.models.map((m) => <option key={m} value={m}>{m}</option>)}
              </select>
            ) : (
              <input id={id('model')} className={`${field} font-mono`} value={draft.model_id ?? ''} onChange={(e) => setDraft({ ...draft, model_id: e.target.value })} />
            )}
          </Field>
          <Field
            label="API key"
            htmlFor={id('key')}
            hint={
              inUseOrigin
                ? `Stored encrypted and sent only to ${inUseOrigin}. Leave empty to keep it. Each server keeps its own key.`
                : 'Stored encrypted and sent only to the server it is entered for. Servers on your network may need none.'
            }
          >
            <input id={id('key')} type="password" className={field} value={key} placeholder={role.api_key ?? '(none)'} onChange={(e) => setKey(e.target.value)} />
          </Field>
          {priced && (
            <Field
              label="Price per call, in US dollars"
              htmlFor={id('price')}
              hint={
                (role.paid && storedPrice === ''
                  ? 'This is a paid endpoint and no price is entered: runs on it are refused until you enter one (zero included). '
                  : '') +
                'One row, one question; up to six decimals. Empty means not priced. The price belongs to this server: moving the URL to another server clears it.'
              }
            >
              <input
                id={id('price')}
                data-testid={id('price')}
                className={`${field} font-mono`}
                inputMode="decimal"
                placeholder="not entered"
                value={price}
                onChange={(e) => setPrice(e.target.value)}
              />
            </Field>
          )}
          {moving && (inUseOrigin || keptForDraft) && (
            <p role="status" data-testid={id('key-on-move')} className="mb-4 text-xs rounded-control p-3 bg-slate-50 dark:bg-slate-800/60 text-slate-700 dark:text-slate-200">
              {inUseOrigin && inUseOrigin !== draftOrigin && <>The key for {inUseOrigin} is kept for that server and sent nowhere else. </>}
              {keptForDraft
                ? <>Saving uses the key stored earlier for {keptForDraft.origin}.</>
                : <>No key is stored for {draftOrigin ?? 'this server'}; enter one above if it needs one.</>}
            </p>
          )}
          {storedKeys.length > 0 && (
            <div className="mb-4" data-testid={id('stored-keys')}>
              <div className="text-sm font-medium mb-1.5 text-slate-800 dark:text-slate-200">Stored keys</div>
              <ul className="stack-y-1.5">
                {storedKeys.map((k) => (
                  <li key={k.origin} className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="font-mono text-slate-700 dark:text-slate-300">{k.origin}</span>
                    <span className="font-mono text-slate-500 dark:text-slate-400">{k.api_key}</span>
                    <span className={`px-2 py-0.5 rounded-full ${k.in_use ? 'bg-green-500/10 text-green-700 dark:text-green-400' : 'bg-slate-500/10 text-slate-600 dark:text-slate-400'}`}>
                      {k.in_use ? 'in use' : 'kept for this server'}
                    </span>
                    <Button
                      size="sm"
                      variant="secondary"
                      aria-label={`Delete the key for ${k.origin}`}
                      onClick={() => {
                        if (window.confirm(`Delete the ${role.role} endpoint's API key for ${k.origin}? It cannot be recovered; you would enter it again.`)) {
                          void deleteKey(role.role, k.origin);
                        }
                      }}
                    >
                      Delete
                    </Button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
      {role.role === 'classifier' && <TemplatePicker />}
      {role.role === 'judge' && <RubricPicker />}
      <RoleCapabilityLine role={role.role} />
      {role.role === 'judge' && (
        <p className="mb-4 text-xs rounded-control p-3 bg-slate-100 dark:bg-slate-900 text-slate-600 dark:text-slate-400">{ONE_MODEL_CALLOUT}</p>
      )}
      <Button
        onClick={() =>
          void saveRole(role.role, {
            ...draft,
            api_key: key ? key : null,
            ...(priced && !inherits && !delegated ? priceWrite(role.price_per_call_usd, price) : {}),
          })
        }
      >
        Save the {role.role} endpoint
      </Button>
    </section>
  );
}

function OperatorNameCard() {
  const settings = useSettingsStore((s) => s.settings);
  const saveSetting = useSettingsStore((s) => s.saveSetting);
  const current = settings.find((s) => s.key === 'operator_name')?.value ?? '';
  const [name, setName] = useState(current);
  const [nameFrom, setNameFrom] = useState(current);
  if (nameFrom !== current) {
    setNameFrom(current);
    setName(current);
  }
  return (
    <section className={card} aria-labelledby="who-title" data-testid="operator-name">
      <h2 id="who-title" className="font-semibold mb-1 text-slate-900 dark:text-slate-100">Your name</h2>
      <p className="text-xs mb-4 text-slate-500 dark:text-slate-400">Recorded as who started a run or decided a review. Left empty, the deployment&apos;s OPERATOR_NAME (normally &quot;operator&quot;) is recorded instead.</p>
      <Field label="Name" htmlFor="operator-name-input">
        <input id="operator-name-input" className={field} value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Button onClick={() => void saveSetting('operator_name', name)}>Save your name</Button>
    </section>
  );
}

function OtherAppsCard() {
  const settings = useSettingsStore((s) => s.settings);
  const saveSetting = useSettingsStore((s) => s.saveSetting);
  const clearSecret = useSettingsStore((s) => s.clearSecret);
  const health = useHealthStore((s) => s.health);
  const token = settings.find((s) => s.key === 'hf_token');
  const [value, setValue] = useState('');
  const [confirmingClear, setConfirmingClear] = useState(false);
  const app = (name: 'millm' | 'mistudio', label: string, Icon: typeof Server) => {
    const dep = health?.dependencies[name];
    const ok = dep?.ok ?? false;
    return (
      <div className="flex items-center gap-2 text-sm mb-2">
        <span className={`inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-full ${ok ? APP_CHIP_CLASSES[name] : 'bg-slate-500/10 text-slate-500 dark:text-slate-400'}`}>
          <Icon size={12} aria-hidden="true" /> {label}
        </span>
        {/* An address breaks anywhere: an in-cluster one is wider than a phone (2026-11-27). */}
        <span className="min-w-0 break-all font-mono text-xs text-slate-500 dark:text-slate-400">{dep?.url ?? 'not configured (deployment setting)'}</span>
        {ok && <CheckCircle2 size={14} className="text-green-600 dark:text-green-400" aria-label="connected" />}
      </div>
    );
  };
  return (
    <section className={card} aria-labelledby="apps-title">
      <h2 id="apps-title" className="font-semibold mb-4 text-slate-900 dark:text-slate-100">Other apps</h2>
      {app('millm', 'miServer', Server)}
      {app('mistudio', 'miWorkbench', Link2)}
      <div className="mt-4">
        <Field label="Hugging Face token" htmlFor="hf-token" hint="Stored encrypted and used only by workers. Every publish is private unless you choose public when you publish.">
          <input id="hf-token" type="password" className={field} value={value} placeholder={token?.is_set ? token.value ?? '' : '(not set)'} onChange={(e) => setValue(e.target.value)} />
        </Field>
        <div className="flex flex-wrap gap-2">
          <Button disabled={!value} onClick={() => void saveSetting('hf_token', value).then((ok) => ok && setValue(''))}>
            Save the Hugging Face token
          </Button>
          {token?.is_set && !confirmingClear && (
            <Button variant="danger" onClick={() => setConfirmingClear(true)} data-testid="hf-token-clear">
              Clear the Hugging Face token
            </Button>
          )}
        </div>
        {token?.is_set && confirmingClear && (
          <div role="alertdialog" aria-labelledby="hf-token-clear-title" className="mt-3 rounded-control border border-amber-300 dark:border-amber-500/40 bg-amber-50 dark:bg-amber-500/10 p-3 text-sm text-slate-800 dark:text-slate-200" data-testid="hf-token-clear-confirm">
            <p id="hf-token-clear-title" className="font-medium">Clear the stored Hugging Face token?</p>
            <p className="mt-1">
              These stop working until you save a token again: importing gated or private datasets, publishing to the Hugging
              Face Hub, the publish checks, and re-verifying published file hashes on the Hub. Importing public datasets keeps
              working. Asks for the Settings personal identification number (PIN) when one is set.
            </p>
            <div className="mt-2 flex gap-2">
              <Button
                size="sm"
                variant="danger"
                onClick={() => void clearSecret('hf_token').then((ok) => ok && setConfirmingClear(false))}
              >
                Clear the token
              </Button>
              <Button size="sm" variant="secondary" onClick={() => setConfirmingClear(false)}>
                Keep the token
              </Button>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}

export function SettingsPanel({ panel }: { panel: PanelDef }) {
  const loadSettings = useSettingsStore((s) => s.loadSettings);
  const roles = useSettingsStore((s) => s.roles);
  const error = useSettingsStore((s) => s.error);
  const notice = useSettingsStore((s) => s.notice);
  const warning = useSettingsStore((s) => s.warning);
  const loaded = useSettingsStore((s) => s.loaded);
  const health = useHealthStore((s) => s.health);
  useEffect(() => {
    void loadSettings();
  }, [loadSettings]);
  useRefreshOnReturn(loadSettings);

  return (
    <>
      <PageHead help="settings" title={panel.title} subtitle={panel.subtitle} />
      {error && <p role="alert" className="mb-4 text-sm text-red-700 dark:text-red-400">{error}</p>}
      {notice && !error && <p className="mb-4 text-sm text-green-700 dark:text-green-400">{notice}</p>}
      {warning && !error && (
        <p role="status" data-testid="settings-warning" className="mb-4 text-sm rounded-control p-3 bg-amber-50 dark:bg-amber-950 text-amber-800 dark:text-amber-300">
          {warning}
        </p>
      )}
      {!loaded && (
        <div className="mb-4 flex items-center gap-2 text-sm text-slate-500 dark:text-slate-400" data-testid="settings-loading">
          <Spinner size="sm" /> Loading settings…
        </div>
      )}
      <div className="grid gap-5 lg:grid-cols-2">
        <SettingsPinCard />
        <OperatorNameCard />
        <OtherAppsCard />
        {roles.map((role) => <RoleCard key={role.role} role={role} />)}
        <AgentAccessCard />
        {/* Agent requests moved to their own screen (2026-10-20); this card points there. */}
        <section className={card} aria-labelledby="approvals-moved-title" data-testid="settings-approvals-link">
          <h2 id="approvals-moved-title" className="font-semibold mb-1 text-slate-900 dark:text-slate-100">Agent requests</h2>
          <p className="text-xs mb-2 text-slate-500 dark:text-slate-400">
            Requests waiting for your approval, and the ones already decided, are on the Approvals screen.
          </p>
          <Button variant="secondary" size="sm" onClick={() => navigate('approvals')}>
            Open Approvals
          </Button>
        </section>
        <section className={card} aria-labelledby="shortcut-level-title">
          <h2 id="shortcut-level-title" className="font-semibold mb-1 text-slate-900 dark:text-slate-100">Shortcut warning level</h2>
          <p className="text-xs mb-2 text-slate-500 dark:text-slate-400">
            The global margin a metadata column must clear, above chance and the permuted-label control, before the shortcut audit warns. Each
            dataset may override it, with a reason. Agents can read it and ask to change it, with a reason; each request waits for you on the Approvals screen.
          </p>
          <ShortcutLevelControl datasetId={null} />
        </section>
        <section className={card} aria-labelledby="storage-title">
          <h2 id="storage-title" className="font-semibold mb-1 text-slate-900 dark:text-slate-100">Storage</h2>
          <p className="text-xs mb-2 text-slate-500 dark:text-slate-400">Rows live as Parquet on the data volume. PostgreSQL keeps metadata, labels and lineage only.</p>
          <div className="font-mono text-xs text-slate-700 dark:text-slate-300">{health?.dependencies.data_volume.path ?? '/data/dataworks'}</div>
          <p className="text-xs mt-2 text-slate-500 dark:text-slate-400">
            The largest upload and the import confirmation size are under Environment, below.
          </p>
        </section>
        <EnvironmentCard />
        <CorrectionsCard />
        <ModelFamiliesCard />
      </div>
    </>
  );
}
