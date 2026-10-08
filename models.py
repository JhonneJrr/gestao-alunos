"""Modelos do esquema final criado por db.criar_tabelas()."""

from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer,
    Numeric, SmallInteger, String, Text, Time, UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Aluno(Base):
    __tablename__ = "alunos"
    __table_args__ = (UniqueConstraint("matricula"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(String(100))
    idade: Mapped[int | None] = mapped_column(Integer)
    matricula: Mapped[str] = mapped_column(String(20))
    media: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), server_default=text("0"))
    turma_id: Mapped[int | None] = mapped_column(ForeignKey("turmas.id", ondelete="SET NULL"))


class Semestre(Base):
    __tablename__ = "semestres"
    __table_args__ = (
        CheckConstraint("fim > inicio"),
        Index("semestres_unico_ativo", text("(true)"), unique=True,
              postgresql_where=text("encerrado_em IS NULL")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(String(40))
    inicio: Mapped[date] = mapped_column(Date)
    fim: Mapped[date] = mapped_column(Date)
    encerrado_em: Mapped[datetime | None] = mapped_column(DateTime)


class Disciplina(Base):
    __tablename__ = "disciplinas"
    __table_args__ = (
        Index("disciplinas_semestre_turma_nome", "semestre_id", text("COALESCE(turma_id, 0)"),
              "nome", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(String(100))
    carga_horaria: Mapped[int] = mapped_column(Integer)
    semestre_id: Mapped[int | None] = mapped_column(ForeignKey("semestres.id"))
    professor_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id", ondelete="SET NULL"))
    turma_id: Mapped[int | None] = mapped_column(ForeignKey("turmas.id", ondelete="SET NULL"))
    sala_id: Mapped[int | None] = mapped_column(ForeignKey("salas.id", ondelete="SET NULL"))


class Grade(Base):
    __tablename__ = "grade"
    __table_args__ = (
        CheckConstraint("dia_semana BETWEEN 1 AND 7"),
        CheckConstraint("hora_fim > hora_inicio"),
        UniqueConstraint("disciplina_id", "dia_semana", "hora_inicio"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    disciplina_id: Mapped[int | None] = mapped_column(ForeignKey("disciplinas.id", ondelete="CASCADE"))
    dia_semana: Mapped[int | None] = mapped_column(SmallInteger)
    hora_inicio: Mapped[time | None] = mapped_column(Time)
    hora_fim: Mapped[time | None] = mapped_column(Time)
    sala_id: Mapped[int | None] = mapped_column(ForeignKey("salas.id", ondelete="SET NULL"))


class Matricula(Base):
    __tablename__ = "matriculas"
    __table_args__ = (UniqueConstraint("aluno_id", "disciplina_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    aluno_id: Mapped[int | None] = mapped_column(ForeignKey("alunos.id", ondelete="CASCADE"))
    disciplina_id: Mapped[int | None] = mapped_column(ForeignKey("disciplinas.id", ondelete="CASCADE"))


class Usuario(Base):
    __tablename__ = "usuarios"
    __table_args__ = (
        UniqueConstraint("email"), UniqueConstraint("aluno_id"),
        CheckConstraint("perfil IN ('escola', 'professor', 'aluno')"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(120))
    senha_hash: Mapped[str] = mapped_column(Text)
    perfil: Mapped[str] = mapped_column(String(10))
    aluno_id: Mapped[int | None] = mapped_column(ForeignKey("alunos.id", ondelete="CASCADE"))
    senha_provisoria: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    nome: Mapped[str | None] = mapped_column(String(100))


class ProfessorOcupacao(Base):
    __tablename__ = "professor_ocupacoes"
    __table_args__ = (
        CheckConstraint("dia_semana BETWEEN 1 AND 7"),
        CheckConstraint("hora_fim > hora_inicio"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    professor_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"))
    dia_semana: Mapped[int] = mapped_column(SmallInteger)
    hora_inicio: Mapped[time] = mapped_column(Time)
    hora_fim: Mapped[time] = mapped_column(Time)
    motivo: Mapped[str] = mapped_column(String(100), server_default=text("''"))


class Avaliacao(Base):
    __tablename__ = "avaliacoes"
    __table_args__ = (
        CheckConstraint("peso >= 0", name="avaliacoes_peso_check"),
        CheckConstraint("tipo IN ('obrigatoria', 'participacao', 'extra', 'recuperacao', 'final')"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    disciplina_id: Mapped[int] = mapped_column(ForeignKey("disciplinas.id", ondelete="CASCADE"))
    nome: Mapped[str] = mapped_column(String(100))
    peso: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    periodo_id: Mapped[str | None] = mapped_column(String(10))
    tipo: Mapped[str] = mapped_column(String(14), server_default=text("'extra'"))
    item_id: Mapped[str | None] = mapped_column(String(10))
    publicada: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    prazo: Mapped[date | None] = mapped_column(Date)


class Nota(Base):
    __tablename__ = "notas"
    __table_args__ = (CheckConstraint("valor >= 0 AND valor <= 10"),)

    avaliacao_id: Mapped[int] = mapped_column(ForeignKey("avaliacoes.id", ondelete="CASCADE"), primary_key=True)
    aluno_id: Mapped[int] = mapped_column(ForeignKey("alunos.id", ondelete="CASCADE"), primary_key=True)
    valor: Mapped[Decimal] = mapped_column(Numeric(4, 2))


class RegraAvaliacao(Base):
    __tablename__ = "regra_avaliacao"
    __table_args__ = (CheckConstraint("id = 1"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    dados: Mapped[dict | list] = mapped_column(JSONB)


class Conselho(Base):
    __tablename__ = "conselho"

    aluno_id: Mapped[int] = mapped_column(ForeignKey("alunos.id", ondelete="CASCADE"), primary_key=True)
    disciplina_id: Mapped[int] = mapped_column(ForeignKey("disciplinas.id", ondelete="CASCADE"), primary_key=True)


class Aula(Base):
    __tablename__ = "aulas"
    __table_args__ = (
        UniqueConstraint("disciplina_id", "data"),
        CheckConstraint("status IN ('agendada', 'cancelada')"),
        CheckConstraint("origem IN ('grade', 'extra')"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    disciplina_id: Mapped[int] = mapped_column(ForeignKey("disciplinas.id", ondelete="CASCADE"))
    data: Mapped[date] = mapped_column(Date)
    remarcada_de: Mapped[date | None] = mapped_column(Date)
    hora_inicio: Mapped[time | None] = mapped_column(Time)
    hora_fim: Mapped[time | None] = mapped_column(Time)
    status: Mapped[str] = mapped_column(String(10), server_default=text("'agendada'"))
    origem: Mapped[str] = mapped_column(String(5), server_default=text("'extra'"))


class Presenca(Base):
    __tablename__ = "presencas"

    aula_id: Mapped[int] = mapped_column(ForeignKey("aulas.id", ondelete="CASCADE"), primary_key=True)
    aluno_id: Mapped[int] = mapped_column(ForeignKey("alunos.id", ondelete="CASCADE"), primary_key=True)
    presente: Mapped[bool] = mapped_column(Boolean)


class Aviso(Base):
    __tablename__ = "avisos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    titulo: Mapped[str] = mapped_column(String(100))
    mensagem: Mapped[str] = mapped_column(Text)
    data: Mapped[date] = mapped_column(Date)
    disciplina_id: Mapped[int | None] = mapped_column(ForeignKey("disciplinas.id", ondelete="CASCADE"))
    autor_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id", ondelete="SET NULL"))


class Turma(Base):
    __tablename__ = "turmas"
    __table_args__ = (
        UniqueConstraint("nome"),
        Index("turmas_nome_minusculo", text("lower(nome)"), unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(String(40))


class Sala(Base):
    __tablename__ = "salas"
    __table_args__ = (
        UniqueConstraint("nome"),
        Index("salas_nome_minusculo", text("lower(nome)"), unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(String(60))


class Evento(Base):
    __tablename__ = "eventos"
    __table_args__ = (
        CheckConstraint("tipo IN ('prova','entrega','evento','gincana','reuniao','conselho','feriado','bimestre')"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tipo: Mapped[str] = mapped_column(String(20))
    titulo: Mapped[str] = mapped_column(String(120))
    data: Mapped[date] = mapped_column(Date)
    fim: Mapped[date | None] = mapped_column(Date)
    hora_inicio: Mapped[time | None] = mapped_column(Time)
    hora_fim: Mapped[time | None] = mapped_column(Time)
    todas_turmas: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    disciplina_id: Mapped[int | None] = mapped_column(ForeignKey("disciplinas.id", ondelete="SET NULL"))
    descricao: Mapped[str] = mapped_column(String(500), server_default=text("''"))


class EventoTurma(Base):
    __tablename__ = "eventos_turmas"

    evento_id: Mapped[int] = mapped_column(ForeignKey("eventos.id", ondelete="CASCADE"), primary_key=True)
    turma_id: Mapped[int] = mapped_column(ForeignKey("turmas.id", ondelete="CASCADE"), primary_key=True)


class PedidoAula(Base):
    __tablename__ = "pedidos_aula"
    __table_args__ = (
        CheckConstraint("hora_fim > hora_inicio"),
        CheckConstraint("status IN ('pendente','aprovada','recusada','sugestao')"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    professor_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id", ondelete="CASCADE"))
    disciplina_id: Mapped[int] = mapped_column(ForeignKey("disciplinas.id", ondelete="CASCADE"))
    data: Mapped[date] = mapped_column(Date)
    hora_inicio: Mapped[time] = mapped_column(Time)
    hora_fim: Mapped[time] = mapped_column(Time)
    sala_id: Mapped[int | None] = mapped_column(ForeignKey("salas.id", ondelete="SET NULL"))
    motivo: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(10), server_default=text("'pendente'"))
    resposta: Mapped[str] = mapped_column(String(300), server_default=text("''"))
    sug_data: Mapped[date | None] = mapped_column(Date)
    sug_hora_inicio: Mapped[time | None] = mapped_column(Time)
    sug_hora_fim: Mapped[time | None] = mapped_column(Time)
    sug_sala_id: Mapped[int | None] = mapped_column(ForeignKey("salas.id", ondelete="SET NULL"))
    aula_id: Mapped[int | None] = mapped_column(ForeignKey("aulas.id", ondelete="SET NULL"))
    criado_em: Mapped[datetime] = mapped_column(DateTime, server_default=text("now()"))
