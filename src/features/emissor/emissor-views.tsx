import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Analysis, Certificate, EmissionResult, Holder, Operation, OwnerReview, Preparation, Property, PropertyLookup, PropertyOutcome, Validation } from "./emissor-types";
import { operationBusy } from "./emissor-types";
import { emissionElapsed, emissionRowClass } from "./emission-progress-state";

export function Field({ label, value, onChange, type = "text", placeholder, readOnly = false, disabled = false, orderNumber = false }: {
  label: string; value: string; onChange?(value: string): void; type?: string; placeholder?: string; readOnly?: boolean; disabled?: boolean; orderNumber?: boolean;
}) {
  return <label className="emissor-field"><span>{label}</span><input aria-label={label} type={type} value={value} inputMode={orderNumber ? "numeric" : undefined} onChange={event => onChange?.(orderNumber ? event.target.value.replace(/[^0-9.]/g, "") : event.target.value)} placeholder={placeholder} readOnly={readOnly} disabled={disabled} autoComplete={type === "password" ? "new-password" : "off"} /></label>;
}

export function Notices({ items }: { items?: string[] }) {
  return items?.length ? <ul className="emissor-notices">{items.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul> : null;
}

export function Modal({ title, children, onClose }: { title: string; children: ReactNode; onClose(): void }) {
  const element = useRef<HTMLElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    element.current?.focus();
    const keydown = (event: KeyboardEvent) => {
      if (event.key === "Escape") { event.preventDefault(); close.current(); }
      if (event.key !== "Tab" || !element.current) return;
      const focusable = Array.from(element.current.querySelectorAll<HTMLElement>('button:not(:disabled),input:not(:disabled),select:not(:disabled),[tabindex="0"]'));
      const first = focusable[0], last = focusable[focusable.length - 1];
      if (event.shiftKey && (document.activeElement === first || document.activeElement === element.current)) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    };
    document.addEventListener("keydown", keydown);
    return () => { document.removeEventListener("keydown", keydown); previous?.focus(); };
  }, []);
  return <div className="emissor-modal-backdrop"><section ref={element} tabIndex={-1} role="dialog" aria-modal="true" aria-label={title} className="emissor-modal"><header><h2>{title}</h2><button type="button" aria-label="Fechar diálogo" onClick={onClose}>×</button></header>{children}</section></div>;
}

export function HolderDetails({ holder }: { holder: Holder }) {
  return <div className="emissor-fields"><Field label={holder.holderType === "PJ" ? "Razão social" : "Nome completo"} value={holder.name} readOnly /><Field label={holder.holderType === "PJ" ? "CNPJ" : "CPF"} value={holder.document} readOnly />{holder.holderType === "PF" ? <><Field label="Nome da mãe" value={holder.motherName || ""} readOnly /><Field label="Data de nascimento" value={holder.birthDate || ""} type="date" readOnly /></> : null}</div>;
}

export function PeopleProperties({ sellers, properties, outcomes, lookups, analysis, loading, onRetryOrder, onRemoveHolder, onProperty }: {
  sellers: Holder[]; properties: Property[]; outcomes: PropertyOutcome[]; lookups: Record<string, PropertyLookup>; analysis: Analysis | null; loading: boolean;
  onRetryOrder(): void; onRemoveHolder(document: string): void; onProperty(property: Property): void;
}) {
  return <>
    <div className="emissor-section-heading"><div><h2>Pessoas e imóveis do pedido</h2><p>Confira os cadastros retornados pela API Tri7.</p></div><button disabled={loading} onClick={onRetryOrder}>Reconsultar pedido</button></div>
    <Notices items={analysis?.warnings} />
    <div className="emissor-card"><h3>Outorgantes ({sellers.length})</h3>{sellers.length ? <div className="emissor-holder-list">{sellers.map(holder => <details className="emissor-holder" key={holder.document}><summary><span><b>{holder.name}</b><small>{holder.holderType} · {holder.document}{holder.complete === false ? " · Cadastro incompleto" : ""}</small></span><span>Visualizar dados</span></summary><HolderDetails holder={holder} />{holder.complete === false ? <p className="emissor-warning">Corrija os dados obrigatórios na Tri7 e reconsulte o pedido.</p> : null}<button className="emissor-danger" disabled={loading} onClick={() => onRemoveHolder(holder.document)}>Remover da emissão</button></details>)}</div> : <p>Nenhum outorgante válido encontrado. Confira o pedido na Tri7 e reconsulte.</p>}</div>
    <div className="emissor-card"><div className="emissor-section-heading"><div><h3>Imóveis e matrículas</h3><p>{!properties.length ? (loading ? "Consultando matrículas…" : "Imóvel não identificado") : analysis?.scope === "mixed" ? "Imóveis urbanos e rurais" : analysis?.scope === "rural" ? "Imóvel rural" : analysis?.scope === "urban" ? "Imóvel urbano" : "Aguardando classificação"}</p></div></div>
      {outcomes.filter(item => item.error).map(item => <p role="alert" className="emissor-warning" key={item.matricula}>Matrícula {item.matricula}: {item.error}</p>)}
      <div className="emissor-property-list">{properties.map(property => <PropertyCard key={property.matricula} property={property} lookup={lookups[property.matricula]} candidates={analysis?.holderChoices.find(choice => choice.matricula === property.matricula)?.candidates ?? sellers.filter(holder => holder.complete !== false)} selectionRequired={analysis?.holderChoices.find(choice => choice.matricula === property.matricula)?.selectionRequired ?? !property.certificateHolder} onChange={onProperty} />)}</div>
    </div>
  </>;
}

function PropertyCard({ property, lookup, candidates, selectionRequired, onChange }: { property: Property; lookup?: PropertyLookup; candidates: Holder[]; selectionRequired: boolean; onChange(property: Property): void }) {
  const rural = property.propertyType === "rural";
  const owner = property.certificateHolder;
  const preview = lookup?.urbanPreview;
  const ruralData = lookup?.ruralData;
  const extraOwners = (property.owners ?? []).filter(item => item.document !== owner?.document);
  const emitAll = Boolean(property.additionalCertificateHolders?.length);
  const patch = (changes: Partial<Property>) => onChange({ ...property, ...changes });
  return <section className="emissor-property"><div className="emissor-section-heading"><h3>Matrícula {property.matricula}</h3><span className="emissor-chip">{rural ? "Rural" : "Urbano"}</span></div>
    <div className="emissor-fields">
      <Field label="Rua / Logradouro" value={property.street || ""} readOnly />
      {!rural ? <><Field label="Quadra" value={property.block || ""} readOnly /><Field label="Lote" value={property.lot || ""} readOnly /><Field label="Bairro" value={property.neighborhood || ""} readOnly /><Field label="Cidade" value={preview?.city || ""} readOnly /><Field label="Inscrição municipal" value={preview?.municipalInscriptions?.join(", ") || ""} readOnly /></> : <>
        <ApiChoice label="Código do Imóvel Rural (INCRA)" value={property.ruralCode || ""} values={ruralData?.ruralCodes} onChange={value => patch({ ruralCode: value })} />
        <ApiChoice label="CIB" value={property.cib || ""} values={ruralData?.cibs} onChange={value => patch({ cib: value })} />
        {ruralData && ruralData.addresses.length > 1 ? <label className="emissor-field"><span>UF e Município Sede</span><select aria-label={`UF e Município Sede da matrícula ${property.matricula}`} value={`${property.uf}|${property.municipality}`} onChange={event => { const [uf, municipality] = event.target.value.split("|"); patch({ uf, municipality }); }}>{ruralData.addresses.map(address => <option key={`${address.uf}|${address.municipality}`} value={`${address.uf}|${address.municipality}`}>{address.uf} — {address.municipality}</option>)}</select></label> : <><Field label="UF Sede" value={property.uf || ""} readOnly /><Field label="Município Sede" value={property.municipality || ""} readOnly /></>}
      </>}
      <label className="emissor-field emissor-wide"><span>{rural ? "Outorgante para emissão rural / CCIR" : "Outorgante responsável pela certidão de imóvel"}</span><select aria-label={`Outorgante da matrícula ${property.matricula}`} value={owner?.document ?? ""} onChange={event => { const selected = candidates.find(holder => holder.document === event.target.value) ?? null; patch({ certificateHolder: selected, additionalCertificateHolders: emitAll ? (property.owners ?? []).filter(item => item.document !== selected?.document) : [] }); }}><option value="">Selecione um outorgante…</option>{candidates.map(holder => <option key={holder.document} value={holder.document}>{holder.name} — {holder.document}</option>)}</select></label>
    </div>
    {selectionRequired ? <p className="emissor-warning">Selecione qual outorgante será usado para esta matrícula.</p> : null}
    {(property.owners?.length ?? 0) > 0 ? <p className="emissor-muted">Proprietários retornados pela API: {property.owners!.map(item => `${item.name} (${item.document})`).join("; ")}.</p> : <p className="emissor-warning">A API não retornou proprietários; confira a associação com o outorgante.</p>}
    {extraOwners.length ? <label className="emissor-check"><input type="checkbox" checked={emitAll} onChange={event => patch({ additionalCertificateHolders: event.target.checked ? extraOwners : [] })} /><span>Emitir também para os demais proprietários do imóvel</span></label> : null}
    {rural ? <p className="emissor-muted">Dados rurais ausentes devem ser corrigidos no cadastro do imóvel na Tri7. Reconsulte a matrícula após a atualização.</p> : null}
  </section>;
}

function ApiChoice({ label, value, values, onChange }: { label: string; value: string; values?: string[]; onChange(value: string): void }) {
  return values && values.length > 1 ? <label className="emissor-field"><span>{label}</span><select aria-label={label} value={value} onChange={event => onChange(event.target.value)}>{values.map(item => <option key={item} value={item}>{item}</option>)}</select></label> : <Field label={label} value={value} readOnly />;
}

export function CertificateOptions({ certificates, selected, onToggle }: { certificates: Certificate[]; selected: string[]; onToggle(kind: Certificate["kind"]): void }) {
  return <><h2>Certidões</h2><p className="emissor-muted">Todas começam selecionadas. A disponibilidade segue o tipo de imóvel e de pessoa.</p><div className="emissor-certificate-grid">{certificates.map(certificate => <label className={`emissor-certificate ${certificate.available === false ? "is-disabled" : ""}`} key={certificate.kind}><input type="checkbox" checked={certificate.available !== false && selected.includes(certificate.kind)} disabled={certificate.available === false} onChange={() => onToggle(certificate.kind)} /><span>{certificate.label}{certificate.available === false ? <small>{certificate.unavailableReason ?? "Indisponível para os titulares deste pedido"}</small> : null}</span></label>)}</div></>;
}

export function Review({ orderNumber, sellers, properties, certificates, validation, extensionConnected }: { orderNumber: string; sellers: Holder[]; properties: Property[]; certificates: Certificate[]; validation: Validation | null; extensionConnected: boolean }) {
  return <><h2>Revisão antes da emissão</h2><p className="emissor-muted">Confira o pedido, as matrículas e as certidões antes de abrir os portais.</p><div className="emissor-card"><dl className="emissor-facts"><div><dt>Pedido</dt><dd>{orderNumber}</dd></div><div><dt>Outorgantes</dt><dd>{sellers.length}</dd></div><div><dt>Imóveis</dt><dd>{properties.length}</dd></div><div className="emissor-wide"><dt>Destino das certidões</dt><dd className="emissor-path">{validation?.certificateFolder}</dd></div></dl><h3>Certidões selecionadas</h3><ul>{certificates.map(certificate => <li key={certificate.kind}>{certificate.label}</li>)}</ul></div><div className="emissor-card"><h3>{extensionConnected ? "Extensão do Chrome conectada" : "Extensão do Chrome não conectada"}</h3>{!extensionConnected ? <p className="emissor-warning">No Chrome, abra chrome://extensions, habilite o Modo do desenvolvedor e carregue a pasta da extensão sem compactação. Use “Configurar extensão” para localizar a pasta.</p> : <p>A emissão está pronta para abrir os portais no navegador.</p>}</div></>;
}

export function EmissionClock({ operation, active = true }: { operation: Operation; active?: boolean }) {
  const busy = operationBusy(operation);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!active || !busy || operation.detached || operation.finishedAt || !operation.startedAt) return;
    setNow(Date.now());
    const refresh = () => setNow(Date.now());
    const timer = window.setInterval(refresh, 1000);
    window.addEventListener("focus", refresh); document.addEventListener("visibilitychange", refresh);
    return () => { window.clearInterval(timer); window.removeEventListener("focus", refresh); document.removeEventListener("visibilitychange", refresh); };
  }, [active, busy, operation.operationId, operation.startedAt, operation.finishedAt, operation.detached]);
  return <span className="emissor-emission-clock">Tempo: <output aria-label="Tempo de emissão" aria-live="off">{emissionElapsed(operation, now)}</output></span>;
}

export function EmissionProgress({ operation, active: workspaceActive = true, properties, certificates, busyCommand, onControl, onOpenPath, onOpenPortal, onGed, onFinish, onOwnerReview }: { operation: Operation; active?: boolean; properties: Property[]; certificates: Certificate[]; busyCommand: boolean; onControl(command: string): void; onOpenPath(path: string): void; onOpenPortal(url: string): void; onGed(): void; onFinish(): void; onOwnerReview(): void }) {
  const results = operation.results as EmissionResult[];
  const busy = operationBusy(operation);
  const active = results.find(result => ["Abrindo portal", "Preenchendo dados", "Aguardando usuário/CAPTCHA", "Aguardando download"].includes(result.status));
  const skippable = active && active.status !== "Aguardando download";
  const completed = results.filter(result => result.status === "Concluída").length;
  const failures = results.filter(result => result.status === "Erro").length;
  const skipped = results.filter(result => result.status === "Pulada").length;
  const captured = results.filter(result => result.status === "Erro salvo").length;
  const manual = results.filter(result => result.status === "Requer atenção manual" || result.status === "Aguardando usuário/CAPTCHA").length;
  const title = operation.state === "cancelling" ? "Parando a emissão…" : busy ? "Emissão em andamento" : operation.state === "completed" ? "Emissão concluída" : operation.state === "cancelled" ? "Emissão cancelada" : "Emissão interrompida";
  return <><div className="emissor-section-heading"><div><h2>{title}</h2><p>Pedido {operation.orderNumber || "—"} · Total: {results.length}</p></div></div>
    {operation.detached ? <p className="emissor-warning">O motor foi reiniciado. Os arquivos desta emissão foram preservados; finalize esta revisão ou prepare os PDFs para o GED.</p> : null}{operation.error ? <p role="alert" className="emissor-warning">{operation.error.message}</p> : null}
    <progress className="emissor-progress" aria-label="Progresso da emissão" max={Math.max(1, results.length)} value={results.filter(result => ["Concluída", "Erro salvo", "Pulada", "Erro", "Requer atenção manual"].includes(result.status)).length} />
    <div className="emissor-table-wrap emissor-emission-table"><table aria-label="Certidões da emissão"><thead><tr><th>Titular / Matrícula</th><th>Certidão</th><th>Estado</th><th>Mensagem</th><th>Documento / Portal</th></tr></thead><tbody>{results.map(result => <tr key={result.id} className={`emissor-emission-row ${emissionRowClass(result.status)}`}><td>{result.holder?.name}<small>{result.matricula ? `Matrícula ${result.matricula}` : result.holder?.document}</small></td><td>{certificates.find(item => item.kind === result.kind)?.label || result.kind}{result.propertySuffix ? ` (${result.propertySuffix})` : ""}</td><td><span className={`emissor-result-status ${emissionRowClass(result.status)}`}>{result.status}</span></td><td>{result.message}</td><td><div className="emissor-table-actions">{result.pdfPath ? <button onClick={() => onOpenPath(result.pdfPath!)}>Abrir PDF</button> : null}{result.portalUrl ? <button onClick={() => onOpenPortal(result.portalUrl!)}>Abrir página</button> : null}</div></td></tr>)}</tbody></table>{!results.length ? <p className="emissor-empty">Aguardando o início das certidões…</p> : null}</div>
    <div className="emissor-emission-footer" role="group" aria-label="Resumo da emissão"><span>Concluídas: {completed} · Puladas: {skipped} · Erros: {failures} · Erros salvos: {captured} · Atenção manual: {manual}</span><div className="emissor-emission-tools"><EmissionClock operation={operation} active={workspaceActive} />{operation.orderFolder ? <button onClick={() => onOpenPath(operation.orderFolder!)}>Abrir pasta do pedido</button> : null}</div></div>
    <div className="emissor-actions">{busy ? <><button disabled={!active || busyCommand || operation.state === "cancelling"} onClick={() => onControl("emission.repeat")}>Reiniciar certidão atual</button><button className="emissor-primary" disabled={!skippable || busyCommand || operation.state === "cancelling"} onClick={() => onControl("emission.skip")}>Próxima certidão</button><button className="emissor-attention" disabled={!skippable || busyCommand || operation.state === "cancelling"} onClick={() => onControl("emission.capture")}>Salvar erro em PDF</button><button className="emissor-danger emissor-danger-solid" disabled={busyCommand || operation.state === "cancelling"} onClick={() => onControl("operation.cancel")}>Cancelar emissão</button></> : <>{failures ? <button disabled={busyCommand || operation.detached} onClick={() => onControl("emission.retry")}>Repetir certidões com falha</button> : null}{operation.ownerReview?.length ? <button disabled={busyCommand} onClick={onOwnerReview}>Revisar versões por proprietário</button> : null}<button className="emissor-ged-action" disabled={busyCommand || !operation.orderFolder} onClick={onGed}>Incluir certidões no GED</button><button className="emissor-primary" disabled={busyCommand} onClick={onFinish}>Finalizar emissão</button></>}</div>
    <details className="emissor-card"><summary>Dados dos titulares e imóveis utilizados</summary>{Array.from(new Map(results.filter(result => result.holder).map(result => [result.holder.document, result.holder])).values()).map(holder => <div className="emissor-property" key={holder.document}><h3>{holder.name}</h3><HolderDetails holder={holder} /></div>)}</details>
    {properties.length ? <details className="emissor-card"><summary>Visualizar imóveis do pedido</summary>{properties.map(property => <section className="emissor-property" key={property.matricula}><h3>Matrícula {property.matricula} · {property.propertyType === "rural" ? "Rural" : "Urbano"}</h3><div className="emissor-fields"><Field label="Logradouro" value={property.street || ""} readOnly /><Field label="Outorgante utilizado" value={property.certificateHolder?.name || "Não selecionado"} readOnly />{property.propertyType === "rural" ? <><Field label="Código do Imóvel Rural" value={property.ruralCode || ""} readOnly /><Field label="CIB" value={property.cib || ""} readOnly /><Field label="UF Sede" value={property.uf || ""} readOnly /><Field label="Município Sede" value={property.municipality || ""} readOnly /></> : <><Field label="Quadra" value={property.block || ""} readOnly /><Field label="Lote" value={property.lot || ""} readOnly /><Field label="Bairro" value={property.neighborhood || ""} readOnly /></>}</div></section>)}</details> : null}
  </>;
}

export function OwnerReviewDialog({ choices, pending, error, onApply, onKeepAll }: { choices: OwnerReview[]; pending: boolean; error?: string; onApply(selections: { matricula: string; document: string }[]): void; onKeepAll(): void }) {
  const [selected, setSelected] = useState<Record<string, string>>(() => Object.fromEntries(choices.map(choice => [choice.matricula, choice.choices.some(item => item.holder.document === choice.selectedDocument) ? choice.selectedDocument! : choice.choices[0]?.holder.document || ""])));
  const [confirm, setConfirm] = useState(false);
  return <Modal title="Revisão das versões por proprietário" onClose={onKeepAll}><p>Escolha a versão a manter em cada matrícula. As outras versões serão removidas das pastas dos outorgantes deste pedido.</p>{error ? <p role="alert" className="emissor-warning">{error}</p> : null}{choices.map(choice => <div className="emissor-card" key={choice.matricula}><h3>{choice.label} · Matrícula {choice.matricula}</h3><label className="emissor-field"><span>Manter a certidão emitida em nome de</span><select value={selected[choice.matricula]} aria-label={`Versão da matrícula ${choice.matricula}`} onChange={event => { setSelected(current => ({ ...current, [choice.matricula]: event.target.value })); setConfirm(false); }}>{choice.choices.map(item => <option key={item.holder.document} value={item.holder.document}>{item.holder.name} — {item.holder.document}</option>)}</select></label><small>{choice.choices.reduce((count, item) => count + item.paths.length, 0)} cópia(s) encontradas nas pastas deste pedido.</small></div>)}<label className="emissor-check"><input type="checkbox" checked={confirm} onChange={event => setConfirm(event.target.checked)} /><span>Confirmo a remoção dos PDFs das outras versões. Conferi o proprietário de cada matrícula.</span></label><div className="emissor-actions"><button disabled={pending} onClick={onKeepAll}>Cancelar e manter todas</button><button className="emissor-danger" disabled={!confirm || pending || choices.some(choice => !selected[choice.matricula])} onClick={() => onApply(choices.map(choice => ({ matricula: choice.matricula, document: selected[choice.matricula] })))}>Manter selecionadas e remover outras</button></div></Modal>;
}

export function GedPreparation({ orderNumber, folder, preparation, pending, onOrder, onFolder, onPrepare, onStart, onOpenPath }: { orderNumber: string; folder: string; preparation: Preparation | null; pending: boolean; onOrder(value: string): void; onFolder(): void; onPrepare(): void; onStart(): void; onOpenPath(path: string): void }) {
  return <><h2>Preparar inclusão no GED</h2><p className="emissor-muted">Confira os PDFs encontrados por vendedor antes de enviar ao Tri7.</p><div className="emissor-card"><div className="emissor-fields"><Field label="Número do pedido para o GED" orderNumber value={orderNumber} onChange={onOrder} placeholder="Ex.: 20.039" disabled={pending} /><div className="emissor-field"><span>Pasta do pedido</span><div className="emissor-inline"><input aria-label="Pasta do pedido" value={folder} readOnly /><button disabled={pending} onClick={onFolder}>Escolher pasta</button></div></div></div><div className="emissor-actions"><button className="emissor-primary emissor-ged-action" disabled={pending || !orderNumber.trim() || !folder} onClick={onPrepare}>Preparar PDFs para o GED</button>{folder ? <button onClick={() => onOpenPath(folder)}>Abrir pasta</button> : null}</div></div><Notices items={preparation?.warnings} />{preparation ? <><p role="status">Pedido {preparation.orderNumber} · {preparation.documents.length} vendedor(es) · {preparation.documents.reduce((count, document) => count + document.pageCount, 0)} página(s).</p><div className="emissor-table-wrap"><table><thead><tr><th>Vendedor</th><th>Documento consolidado</th><th>PDFs</th><th>Páginas</th><th>Números faltantes</th><th>Duplicados</th><th>PDFs com erro</th><th>Avisos</th><th>Prévia</th></tr></thead><tbody>{preparation.documents.map(document => <tr key={document.id}><td>{document.sellerName}</td><td>{document.description}</td><td>{document.pdfCount ?? "—"}</td><td>{document.pageCount}</td><td>{document.missingNumbers?.join(", ") || "Nenhum"}</td><td>{document.duplicateNumbers?.map(number => `${number} (${document.duplicateCounts?.[number] ?? "vários"} PDFs)`).join(", ") || "Nenhum"}</td><td>{document.errorPdfCount ?? 0}</td><td><Notices items={document.warnings} /></td><td><button onClick={() => onOpenPath(document.pdfPath)}>Abrir PDF consolidado</button></td></tr>)}</tbody></table></div><div className="emissor-actions"><button className="emissor-primary emissor-ged-action" disabled={pending || !preparation.documents.length} onClick={onStart}>Incluir no GED</button></div></> : <p className="emissor-empty">Informe o pedido ou selecione uma pasta “Pedido &lt;número&gt;” para preparar os documentos.</p>}</>;
}

export function GedExecution({ operation, pending, reconciled, documents, onCancel, onReconcile, onFinish, onOpenPath }: { operation: Operation; pending: boolean; reconciled: boolean; documents: Record<string, unknown>[] | null; onCancel(): void; onReconcile(): void; onFinish(): void; onOpenPath(path: string): void }) {
  const busy = operationBusy(operation);
  const uncertain = operation.state === "uncertain" || operation.state === "cancelled" || operation.state === "failed";
  return <><div className="emissor-section-heading"><div><h2>{busy ? operation.state === "cancelling" ? "Parando a inclusão no GED…" : "Inclusão no GED em andamento" : "Resultado da inclusão no GED"}</h2><p>Pedido {operation.orderNumber || "—"}. Os PDFs são enviados e aprovados pela API Tri7.</p></div>{operation.orderFolder ? <button onClick={() => onOpenPath(operation.orderFolder!)}>Abrir pasta do pedido</button> : null}</div>{uncertain ? <div className="emissor-callout" role="alert"><b>O resultado da inclusão precisa ser conferido.</b><p>Uma interrupção pode ter ocorrido depois do envio. Consulte o pedido no Tri7 antes de preparar uma nova inclusão.</p>{operation.error?.message}</div> : operation.error ? <p role="alert">{operation.error.message}</p> : null}
    {operation.progress ? <p role="status">{operation.progress.completedCount ?? 0} de {operation.progress.totalCount ?? "—"}. {operation.progress.message}</p> : null}{operation.result ? <p role="status">PDFs incluídos e aprovados pela API Tri7: {operation.result.approvedSellers.length}. {operation.result.cancelled ? "Fluxo interrompido; confira o pedido antes de repetir." : ""}</p> : null}
    <div className="emissor-table-wrap"><table><thead><tr><th>Vendedor</th><th>Estado</th><th>Detalhes</th></tr></thead><tbody>{operation.results.map((row, index) => { const item = row as Record<string, unknown>; return <tr key={String(item.sellerName ?? item.id ?? index)}><td>{String(item.sellerName ?? item.seller_name ?? "Documento")}</td><td>{String(item.status ?? item.state ?? (operation.state === "completed" ? "Incluído e aprovado" : "Aguardando"))}</td><td>{String(item.message ?? item.description ?? "")}</td></tr>; })}</tbody></table></div>
    {documents ? <div className="emissor-card"><h3>Documentos encontrados no GED</h3><p>Consulta concluída. Confira a descrição, os identificadores e o estado de cada documento antes de decidir sobre uma nova inclusão.</p>{documents.length ? <div className="emissor-table-wrap"><table aria-label="Documentos encontrados no GED"><thead><tr><th>Descrição</th><th>Vínculo GED</th><th>Documento GED</th><th>Estado</th><th>Data do estado</th></tr></thead><tbody>{documents.map((document, index) => <tr key={String(document.gedVinculoId ?? document.id ?? index)}><td>{String(document.descricao ?? document.description ?? document.name ?? document.id ?? `Documento ${index + 1}`)}</td><td>{String(document.gedVinculoId ?? document.ged_vinculo_id ?? "—")}</td><td>{String(document.gedDocumentoId ?? document.ged_documento_id ?? document.id ?? "—")}</td><td>{String(document.statusAtual ?? document.status_atual ?? document.status ?? document.state ?? "Não informado")}</td><td>{String(document.dataStatus ?? document.data_status ?? "—")}</td></tr>)}</tbody></table></div> : <p>Nenhum documento retornado na consulta.</p>}</div> : null}
    <div className="emissor-actions">{busy ? <button className="emissor-danger" disabled={pending || operation.state === "cancelling"} onClick={onCancel}>Cancelar inclusão no GED</button> : <>{uncertain && !reconciled ? <button disabled={pending} onClick={onReconcile}>Consultar GED para reconciliar</button> : null}<button className="emissor-primary" disabled={pending || (uncertain && !reconciled)} onClick={onFinish}>Finalizar GED</button></>}</div>
  </>;
}
