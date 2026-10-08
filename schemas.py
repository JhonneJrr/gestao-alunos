"""
CAMADA DE VALIDAÇÃO (schemas.py)  —  ESQUELETO, implemente você mesmo
====================================================================

"Schema" = o formato/contrato dos dados. Com Pydantic, você declara COMO os
dados devem ser quando ENTRAM e quando SAEM da API. O Pydantic valida sozinho:
se o cliente mandar idade=200 ou nome vazio, a API responde 422 automaticamente.

Boas práticas que você deve aplicar:
  - Separe ENTRADA (o que o cliente manda) de SAÍDA (o que a API devolve).
  - Na entrada de criação, NÃO inclua o id (quem gera é o banco).
  - Na saída, inclua o id.
  - Campos sensíveis (ex.: senha) podem entrar, mas NUNCA sair.
"""

from datetime import date, datetime
from typing import Generic, List, Literal, Optional, TypeVar
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from pydantic_core import PydanticCustomError


# --------------------------------------------------------------------------
# ALUNO
# --------------------------------------------------------------------------

class AlunoEntrada(BaseModel):
    nome: str = Field(min_length=1, max_length=100)
    idade: int = Field(ge=0, le=120)
    matricula: str = Field(min_length=1, max_length=20)
    media: float = Field(default=0, ge=0, le=10)
    email: Optional[str] = Field(default=None, min_length=3, max_length=120)
    turma_id: Optional[int] = None


class AlunoAtualizacao(BaseModel):
    nome: Optional[str] = Field(default=None, min_length=1, max_length=100)
    idade: Optional[int] = Field(default=None, ge=0, le=120)
    matricula: Optional[str] = Field(default=None, min_length=1, max_length=20)
    email: Optional[str] = Field(default=None, min_length=3, max_length=120)
    turma_id: Optional[int] = None

    @field_validator("email", mode="before")
    @classmethod
    def email_vazio_como_nulo(cls, email):
        if isinstance(email, str) and not email.strip():
            return None
        return email

    @model_validator(mode="after")
    def validar_campos(self):
        campos = self.model_dump(exclude_unset=True)
        for campo in ("nome", "matricula"):
            if campo in campos and campos[campo] is None:
                raise ValueError(f"{campo} não pode ser nulo")
        return self


class AlunoSaida(BaseModel):
    id: int
    nome: str
    idade: Optional[int]
    matricula: str
    media: float
    turma_id: Optional[int] = None
    turma_nome: Optional[str] = None


class AlunoCriacaoSaida(AlunoSaida):
    senha_provisoria_texto: Optional[str] = None


class MatriculaMantida(BaseModel):
    disciplina_id: int
    disciplina_nome: str


class AlunoAtualizacaoSaida(AlunoCriacaoSaida):
    matriculas_mantidas: List[MatriculaMantida]


# --------------------------------------------------------------------------
# DISCIPLINA  (Desafio 2)
# --------------------------------------------------------------------------

class DisciplinaEntrada(BaseModel):
    nome: str = Field(min_length=1, max_length=100)
    carga_horaria: int = Field(gt=0)
    professor_id: Optional[int] = None
    turma_id: Optional[int] = None
    sala_id: Optional[int] = None

    @field_validator("professor_id")
    @classmethod
    def validar_professor(cls, professor_id):
        if professor_id is None:
            raise ValueError("professor_id não pode ser nulo")
        return professor_id


class DisciplinaAtualizacao(BaseModel):
    nome: Optional[str] = Field(default=None, min_length=1, max_length=100)
    carga_horaria: Optional[int] = Field(default=None, gt=0)
    professor_id: Optional[int] = None
    turma_id: Optional[int] = None
    sala_id: Optional[int] = None

    @model_validator(mode="after")
    def validar_campos(self):
        campos = self.model_dump(exclude_unset=True)
        if not campos:
            raise ValueError("Informe ao menos um campo")
        for campo in ("nome", "carga_horaria"):
            if campo in campos and campos[campo] is None:
                raise ValueError(f"{campo} não pode ser nulo")
        return self


class DisciplinaAninhada(BaseModel):
    id: int
    nome: str
    carga_horaria: int


class DisciplinaSaida(DisciplinaAninhada):
    professor_id: Optional[int] = None
    professor_nome: Optional[str] = None
    turma_id: Optional[int] = None
    sala_id: Optional[int] = None
    turma_nome: Optional[str] = None
    sala_nome: Optional[str] = None


# --------------------------------------------------------------------------
# TURMAS E SALAS
# --------------------------------------------------------------------------

class TurmaEntrada(BaseModel):
    nome: str = Field(min_length=1, max_length=40)

    @field_validator("nome", mode="before")
    @classmethod
    def tirar_espacos(cls, nome):
        return nome.strip() if isinstance(nome, str) else nome


class SalaEntrada(BaseModel):
    nome: str = Field(min_length=1, max_length=60)

    @field_validator("nome", mode="before")
    @classmethod
    def tirar_espacos(cls, nome):
        return nome.strip() if isinstance(nome, str) else nome


class TurmaSaida(BaseModel):
    id: int
    nome: str


class SalaSaida(BaseModel):
    id: int
    nome: str


class ProfessorEntrada(BaseModel):
    nome: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=120)


class DisciplinaResumo(BaseModel):
    id: int
    nome: str


class OcupacaoItem(BaseModel):
    dia_semana: int = Field(ge=1, le=7)
    hora_inicio: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    hora_fim: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    motivo: str = Field(default="", max_length=100)

    @model_validator(mode="after")
    def validar_horarios(self):
        if self.hora_fim <= self.hora_inicio:
            raise ValueError("O fim deve ser depois do início")
        return self


class OcupacoesEntrada(BaseModel):
    itens: List[OcupacaoItem]

    @model_validator(mode="after")
    def validar_sobreposicao(self):
        for indice, item in enumerate(self.itens):
            for outro in self.itens[indice + 1:]:
                if (item.dia_semana == outro.dia_semana
                        and item.hora_inicio < outro.hora_fim and outro.hora_inicio < item.hora_fim):
                    raise ValueError("Horários ocupados se sobrepõem")
        return self


class ProfessorSaida(BaseModel):
    id: int
    nome: Optional[str]
    email: str
    disciplinas: List[DisciplinaResumo]
    ocupacoes: List[OcupacaoItem]


class ProfessorCriacaoSaida(BaseModel):
    id: int
    nome: str
    email: str
    senha_provisoria_texto: str


# --------------------------------------------------------------------------
# SEMESTRES
# --------------------------------------------------------------------------

class SemestreEntrada(BaseModel):
    nome: str = Field(min_length=1, max_length=40)
    inicio: date
    fim: date

    @model_validator(mode="after")
    def validar_datas(self):
        if self.fim <= self.inicio:
            raise ValueError("O fim deve ser depois do início")
        return self


class SemestreSaida(SemestreEntrada):
    id: int
    encerrado_em: Optional[datetime]


# --------------------------------------------------------------------------
# GRADE
# --------------------------------------------------------------------------

class GradeItem(BaseModel):
    dia_semana: int = Field(ge=1, le=7)
    hora_inicio: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    hora_fim: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    sala_id: Optional[int] = None

    @model_validator(mode="after")
    def validar_horarios(self):
        if self.hora_fim <= self.hora_inicio:
            raise ValueError("O fim deve ser depois do início")
        return self


class GradeEntrada(BaseModel):
    itens: List[GradeItem]


class GradeSaida(GradeEntrada):
    aulas_geradas: int


# --------------------------------------------------------------------------
# ASSISTENTE DE GRADE
# --------------------------------------------------------------------------

class IAMensagem(BaseModel):
    papel: Literal["usuario", "ia"]
    texto: str = Field(min_length=1, max_length=2000)


class IAGradeEntrada(BaseModel):
    mensagens: List[IAMensagem] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def validar_ultima_mensagem(self):
        if self.mensagens[-1].papel != "usuario":
            raise ValueError("A última mensagem deve ser do usuário")
        return self


class IAHorarioProposto(BaseModel):
    # A janela é conferida na regra pura, para devolver o motivo em recusados.
    dia_semana: int
    hora_inicio: str
    hora_fim: str
    sala_id: Optional[int] = None


class IAPropostaGerada(BaseModel):
    disciplina_id: int
    itens: List[IAHorarioProposto]


class IAGradeGerada(BaseModel):
    resposta: str
    proposta: List[IAPropostaGerada]


class IAPropostaSaida(BaseModel):
    disciplina_id: int
    disciplina_nome: str
    professor_nome: Optional[str]
    itens: List[GradeItem]


class IARecusado(BaseModel):
    disciplina_id: int
    disciplina_nome: str
    motivo: str


class IAGradeSaida(BaseModel):
    resposta: str
    proposta: List[IAPropostaSaida]
    recusados: List[IARecusado]


# --------------------------------------------------------------------------
# EVENTOS (calendário)
# --------------------------------------------------------------------------

TIPOS_DE_EVENTO = Literal["prova", "entrega", "evento", "gincana", "reuniao", "conselho", "feriado", "bimestre"]
HORA = r"^(?:[01]\d|2[0-3]):[0-5]\d$"


class EventoEntrada(BaseModel):
    # Os textos de erro de conteúdo (título, datas, horários, turmas) saem de regras.validar_evento.
    tipo: TIPOS_DE_EVENTO
    titulo: str = Field(max_length=120)
    data: date
    fim: Optional[date] = None
    hora_inicio: Optional[str] = Field(default=None, pattern=HORA)
    hora_fim: Optional[str] = Field(default=None, pattern=HORA)
    todas_turmas: bool = True
    turma_ids: List[int] = []
    disciplina_id: Optional[int] = None
    descricao: str = Field(default="", max_length=500)


class EventoAtualizacao(BaseModel):
    tipo: Optional[TIPOS_DE_EVENTO] = None
    titulo: Optional[str] = Field(default=None, max_length=120)
    data: Optional[date] = None
    fim: Optional[date] = None
    hora_inicio: Optional[str] = Field(default=None, pattern=HORA)
    hora_fim: Optional[str] = Field(default=None, pattern=HORA)
    todas_turmas: Optional[bool] = None
    turma_ids: Optional[List[int]] = None
    disciplina_id: Optional[int] = None
    descricao: Optional[str] = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validar_campos(self):
        campos = self.model_dump(exclude_unset=True)
        if not campos:
            raise ValueError("Informe ao menos um campo")
        for campo in ("tipo", "titulo", "data", "todas_turmas", "turma_ids", "descricao"):
            if campo in campos and campos[campo] is None:
                raise ValueError(f"{campo} não pode ser nulo")
        return self


class EventoSaida(BaseModel):
    id: int
    tipo: str
    titulo: str
    data: date
    fim: Optional[date]
    hora_inicio: Optional[str]
    hora_fim: Optional[str]
    todas_turmas: bool
    turma_ids: List[int]
    disciplina_id: Optional[int]
    descricao: str


# --------------------------------------------------------------------------
# PEDIDOS DE AULA EXTRA
# --------------------------------------------------------------------------

class PedidoEntrada(BaseModel):
    # O texto de motivo vazio e as conferências de data saem do router (strings em detail).
    disciplina_id: int
    data: date
    hora_inicio: str = Field(pattern=HORA)
    hora_fim: str = Field(pattern=HORA)
    sala_id: Optional[int] = None
    motivo: str = Field(max_length=300)


class PedidoRecusaEntrada(BaseModel):
    motivo: str = Field(max_length=300)


class PedidoSugestaoEntrada(BaseModel):
    data: date
    hora_inicio: str = Field(pattern=HORA)
    hora_fim: str = Field(pattern=HORA)
    sala_id: Optional[int] = None


class PedidoSugestaoSaida(PedidoSugestaoEntrada):
    pass


class PedidoSaida(BaseModel):
    id: int
    professor_id: int
    professor_nome: str
    disciplina_id: int
    disciplina_nome: str
    data: date
    hora_inicio: str
    hora_fim: str
    sala_id: Optional[int]
    motivo: str
    status: Literal["pendente", "aprovada", "recusada", "sugestao"]
    resposta: str
    sugestao: Optional[PedidoSugestaoSaida]
    aula_id: Optional[int]


# --------------------------------------------------------------------------
# AUTH
# --------------------------------------------------------------------------

class LoginEntrada(BaseModel):
    email: str = Field(min_length=3, max_length=120)
    senha: str = Field(min_length=1)


class TrocaSenhaEntrada(BaseModel):
    senha_atual: str = Field(min_length=1)
    senha_nova: str = Field(min_length=8)

    @field_validator("senha_nova")
    @classmethod
    def validar_senha(cls, senha):
        if len(senha.encode("utf-8")) > 72:
            raise ValueError("A senha não pode passar de 72 bytes em UTF-8")
        return senha


class SenhaProvisoriaSaida(BaseModel):
    senha_provisoria_texto: str


class TokenSaida(BaseModel):
    access_token: str
    token_type: str
    perfil: str
    aluno_id: Optional[int]


class UsuarioEntrada(BaseModel):
    email: str = Field(min_length=3, max_length=120)
    senha: str = Field(min_length=6)
    perfil: Literal["escola", "professor", "aluno"]
    aluno_id: Optional[int] = None

    @field_validator("senha")
    @classmethod
    def validar_senha(cls, senha):
        if len(senha.encode("utf-8")) > 72:
            raise ValueError("A senha não pode passar de 72 bytes em UTF-8")
        return senha


class UsuarioSaida(BaseModel):
    id: int
    email: str
    perfil: str
    nome: Optional[str]
    aluno_id: Optional[int]
    senha_provisoria: bool


T = TypeVar("T")


class Pagina(BaseModel, Generic[T]):
    itens: List[T]
    total: int
    pagina: int
    tamanho: int


# --------------------------------------------------------------------------
# AVALIACOES, NOTAS E BOLETIM
# --------------------------------------------------------------------------

class PeriodoAvaliacao(BaseModel):
    id: str = Field(min_length=1, max_length=10)
    nome: str
    inicio: date
    fim: date
    fechado: bool

    @model_validator(mode="after")
    def validar_datas(self):
        if self.inicio >= self.fim:
            raise ValueError("O início do período deve ser antes do fim.")
        return self


class ItemAvaliacao(BaseModel):
    id: str = Field(min_length=1, max_length=10)
    nome: str = Field(max_length=100)
    tipo: str
    peso: float

    @model_validator(mode="after")
    def validar_item(self):
        self.nome = self.nome.strip()
        if not self.nome:
            raise ValueError("O nome do item não pode ser vazio.")
        if self.tipo not in ("Prova", "Trabalho"):
            raise ValueError("O tipo do item deve ser Prova ou Trabalho.")
        if not 0 < self.peso < float("inf"):
            raise ValueError("O peso do item deve ser maior que zero.")
        return self


class ExtrasAvaliacao(BaseModel):
    permitido: bool
    max: int
    peso: float

    @field_validator("max", mode="before")
    @classmethod
    def validar_max(cls, valor):
        if type(valor) is not int or not 0 <= valor <= 5:
            raise ValueError("O máximo de extras deve ser um inteiro de 0 a 5.")
        return valor

    @field_validator("peso")
    @classmethod
    def validar_peso(cls, valor):
        if not 0 < valor < float("inf"):
            raise ValueError("O peso das extras deve ser maior que zero.")
        return valor


class ParticipacaoAvaliacao(BaseModel):
    ativo: bool
    peso: float

    @field_validator("peso")
    @classmethod
    def validar_peso(cls, valor):
        if not 0 < valor < float("inf"):
            raise ValueError("O peso da participação deve ser maior que zero.")
        return valor


class RecuperacaoAvaliacao(BaseModel):
    ativo: bool
    modo: str

    @field_validator("modo")
    @classmethod
    def validar_modo(cls, valor):
        if valor not in ("menor", "media"):
            raise ValueError("O modo de recuperação deve ser menor ou media.")
        return valor


class FinalAvaliacao(BaseModel):
    ativo: bool


class RegraAvaliacao(BaseModel):
    tipo: str
    periodos: List[PeriodoAvaliacao]
    itens: List[ItemAvaliacao]
    extras: ExtrasAvaliacao
    participacao: ParticipacaoAvaliacao
    recuperacao: RecuperacaoAvaliacao
    final: FinalAvaliacao
    arred: str
    mediaMin: float
    freqMin: float
    conselho: bool

    @model_validator(mode="after")
    def validar_regra(self):
        if not 1 <= len(self.periodos) <= 4:
            raise ValueError("Informe de 1 a 4 períodos.")
        if len({p.id for p in self.periodos}) != len(self.periodos):
            raise ValueError("Os ids dos períodos devem ser únicos.")
        for anterior, atual in zip(self.periodos, self.periodos[1:]):
            if anterior.fim >= atual.inicio:
                raise ValueError("Os períodos devem estar em ordem e sem sobreposição.")
        if not self.itens:
            raise ValueError("Informe pelo menos um item obrigatório.")
        if len({i.id for i in self.itens}) != len(self.itens):
            raise ValueError("Os ids dos itens devem ser únicos.")
        if len({i.nome.casefold() for i in self.itens}) != len(self.itens):
            raise ValueError("Os nomes dos itens devem ser únicos.")
        if self.arred not in ("0,1", "0,5", "inteiro"):
            raise ValueError("O arredondamento deve ser 0,1, 0,5 ou inteiro.")
        if not 0 <= self.mediaMin <= 10:
            raise ValueError("A média mínima deve estar entre 0 e 10.")
        if not 0 <= self.freqMin <= 100:
            raise ValueError("A frequência mínima deve estar entre 0 e 100.")
        return self

    @model_validator(mode="wrap")
    @classmethod
    def validar_formato(cls, dados, validar):
        try:
            return validar(dados)
        except ValidationError as erro:
            falha = erro.errors()[0]
            causa = falha.get("ctx", {}).get("error") if falha["type"] == "value_error" else None
            mensagem = str(causa) if causa else "Regra de avaliação inválida: confira os campos obrigatórios, tipos e datas."
            raise PydanticCustomError("regra_invalida", mensagem)


class AvaliacaoEntrada(BaseModel):
    model_config = {"extra": "forbid"}
    nome: str = Field(min_length=1, max_length=100)
    periodo_id: str = Field(min_length=1, max_length=10)

    @field_validator("nome", mode="before")
    @classmethod
    def tirar_espacos(cls, nome):
        return nome.strip() if isinstance(nome, str) else nome


class AvaliacaoAtualizacao(BaseModel):
    model_config = {"extra": "forbid"}
    nome: Optional[str] = Field(default=None, min_length=1, max_length=100)
    publicada: Optional[bool] = None
    prazo: Optional[date] = None

    @field_validator("nome", mode="before")
    @classmethod
    def tirar_espacos(cls, nome):
        return nome.strip() if isinstance(nome, str) else nome

    @model_validator(mode="after")
    def validar_campos(self):
        campos = self.model_dump(exclude_unset=True)
        if not campos:
            raise ValueError("Informe ao menos um campo")
        for campo in ("nome", "publicada"):
            if campo in campos and campos[campo] is None:
                raise ValueError(f"{campo} não pode ser nulo")
        return self


class AvaliacaoResumo(BaseModel):
    id: int
    disciplina_id: int
    nome: str
    peso: float


class AvaliacaoSaida(AvaliacaoResumo):
    periodo_id: Optional[str]
    tipo: str
    item_id: Optional[str]
    publicada: bool
    prazo: Optional[date]


class PublicarAvaliacoesEntrada(BaseModel):
    periodo_id: Optional[str] = None


class NotaEntrada(BaseModel):
    valor: float = Field(ge=0, le=10)


class NotaDaMateria(BaseModel):
    avaliacao: AvaliacaoResumo
    valor: Optional[float]


class BoletimDaMateria(BaseModel):
    disciplina: DisciplinaAninhada
    notas: List[NotaDaMateria]
    media: Optional[float]
    parcial: bool
    situacao: str


class AvaliacaoPendente(BaseModel):
    disciplina: DisciplinaAninhada
    avaliacao: AvaliacaoSaida


# --------------------------------------------------------------------------
# FREQUENCIA
# --------------------------------------------------------------------------

class PresencaItem(BaseModel):
    aluno_id: int
    presente: bool


class ChamadaEntrada(BaseModel):
    data: date
    presencas: List[PresencaItem]


class AulaSaida(BaseModel):
    id: int
    disciplina_id: int
    data: date


class AulaEntrada(BaseModel):
    data: date
    hora_inicio: Optional[str] = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    hora_fim: Optional[str] = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")

    @model_validator(mode="after")
    def validar_horarios(self):
        if (self.hora_inicio is None) != (self.hora_fim is None):
            raise ValueError("Preencha os dois horários ou deixe os dois em branco.")
        if self.hora_inicio is not None and self.hora_fim <= self.hora_inicio:
            raise ValueError("O fim precisa ser depois do início.")
        return self


class AulaAtualizacao(BaseModel):
    status: Optional[Literal["agendada", "cancelada"]] = None
    data: Optional[date] = None
    hora_inicio: Optional[str] = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    hora_fim: Optional[str] = Field(default=None, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")

    @model_validator(mode="after")
    def validar_campos(self):
        campos = self.model_dump(exclude_unset=True)
        if not campos:
            raise ValueError("Informe ao menos um campo")
        for campo in ("status", "data"):
            if campo in campos and campos[campo] is None:
                raise ValueError(f"{campo} não pode ser nulo")
        if ("hora_inicio" in campos) != ("hora_fim" in campos) or (self.hora_inicio is None) != (self.hora_fim is None):
            raise ValueError("Preencha os dois horários ou deixe os dois em branco.")
        return self


class AulaDetalheSaida(AulaSaida):
    hora_inicio: Optional[str]
    hora_fim: Optional[str]
    status: Literal["agendada", "cancelada"]
    origem: Literal["grade", "extra"]
    remarcada_de: Optional[date]


class AgendaItem(BaseModel):
    aula_id: int
    disciplina_id: int
    disciplina_nome: str
    data: date
    hora_inicio: Optional[str]
    hora_fim: Optional[str]
    status: Literal["agendada", "cancelada"]
    origem: Literal["grade", "extra"]
    remarcada_de: Optional[date]
    chamada_feita: bool
    presentes: int
    total: int


class AgendaAulaMes(BaseModel):
    aula_id: int
    disciplina_id: int
    disciplina_nome: str
    status: Literal["agendada", "cancelada"]
    chamada_feita: bool


class AgendaDiaMes(BaseModel):
    data: date
    aulas: List[AgendaAulaMes]


class FrequenciaDaMateria(BaseModel):
    disciplina: DisciplinaAninhada
    percentual: Optional[float]


class AlunoComFrequencia(AlunoSaida):
    percentual: Optional[float]


class AvisoEntrada(BaseModel):
    titulo: str = Field(min_length=1, max_length=100)
    mensagem: str = Field(min_length=1)
    data: date
    disciplina_id: Optional[int] = None


class AvisoAtualizacao(BaseModel):
    titulo: Optional[str] = Field(default=None, min_length=1, max_length=100)
    mensagem: Optional[str] = Field(default=None, min_length=1)
    data: Optional[date] = None

    @model_validator(mode="after")
    def validar_campos(self):
        campos = self.model_dump(exclude_unset=True)
        if not campos:
            raise ValueError("Informe ao menos um campo")
        for campo in ("titulo", "mensagem", "data"):
            if campo in campos and campos[campo] is None:
                raise ValueError(f"{campo} não pode ser nulo")
        return self


class AvisoSaida(AvisoEntrada):
    id: int
    disciplina_nome: Optional[str] = None
    autor_nome: Optional[str] = None


# --------------------------------------------------------------------------
# SITUACAO E DASHBOARD
# --------------------------------------------------------------------------

class SituacaoSaida(BaseModel):
    media_geral: Optional[float]
    frequencia_geral: Optional[float]
    aprovado: Optional[bool]


class ResumoAluno(BaseModel):
    id: int
    nome: str
    media_geral: Optional[float]
    frequencia_geral: Optional[float]


class DashboardSaida(BaseModel):
    total_alunos: int
    total_disciplinas: int
    media_turma: Optional[float]
    frequencia_media: Optional[float]
    alunos_em_risco: List[ResumoAluno]
    ranking: List[ResumoAluno]


# --------------------------------------------------------------------------
# PORTAL
# --------------------------------------------------------------------------

class PortalAlunoSaida(AlunoSaida):
    email: Optional[str]
    semestre_historico: Optional[str]


class PortalProfessorSaida(BaseModel):
    id: int
    nome: Optional[str]
    email: str
    ocupacoes: List[OcupacaoItem]


class PortalDisciplinaSaida(DisciplinaSaida):
    grade: List[GradeItem]


class PortalMatriculaSaida(BaseModel):
    aluno_id: int
    disciplina_id: int


class PortalNotaSaida(BaseModel):
    aluno_id: int
    avaliacao_id: int
    valor: float


class PortalAulaSaida(AulaDetalheSaida):
    remarcada_de: Optional[date]
    chamada_feita: bool
    chamada: Optional[List[PresencaItem]]


class PortalAvisoSaida(AvisoSaida):
    autor_id: Optional[int]


class PortalMetricaDisciplinaSaida(BaseModel):
    disciplina_id: int
    media: Optional[float]
    parcial: bool
    frequencia: Optional[float]


class PortalMetricaSaida(SituacaoSaida):
    aluno_id: int
    disciplinas: List[PortalMetricaDisciplinaSaida]


class PortalResumoSemestreSaida(BaseModel):
    disciplina: DisciplinaAninhada
    total_alunos: int
    aprovados: int
    reprovados: int
    media_turma: Optional[float]
    frequencia_media: Optional[float]


class PortalSemestreEncerradoSaida(SemestreSaida):
    resumo: List[PortalResumoSemestreSaida]


class PortalEstadoSaida(BaseModel):
    usuario: UsuarioSaida
    regra: RegraAvaliacao
    conselho: List[PortalMatriculaSaida]
    semestre: Optional[SemestreSaida]
    semestres_encerrados: List[PortalSemestreEncerradoSaida]
    professores: List[PortalProfessorSaida]
    alunos: List[PortalAlunoSaida]
    disciplinas: List[PortalDisciplinaSaida]
    matriculas: List[PortalMatriculaSaida]
    avaliacoes: List[AvaliacaoSaida]
    notas: List[PortalNotaSaida]
    aulas: List[PortalAulaSaida]
    avisos: List[PortalAvisoSaida]
    metricas: List[PortalMetricaSaida]
    turmas: List[TurmaSaida]
    salas: List[SalaSaida]
    eventos: List[EventoSaida]
    pedidos: List[PedidoSaida]
