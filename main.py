import os
import shutil
import stat
from pathlib import Path

import chess
import chess.engine
from kivy.app import App
from kivy.clock import Clock
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput

ENGINE_TIME = 0.5
LIGHT_COLOR = (0.93, 0.88, 0.78, 1)
DARK_COLOR = (0.46, 0.59, 0.36, 1)
SELECTED_COLOR = (0.95, 0.82, 0.25, 1)


def find_stockfish() -> str | None:
    """Sucht eine ausführbare Stockfish-Binary auf Desktop oder Android."""
    candidates: list[str | None] = [
        os.environ.get("STOCKFISH_PATH"),
        shutil.which("stockfish"),
    ]

    # Typische Pfade unter Android / python-for-android
    android_private = os.environ.get("ANDROID_PRIVATE")
    if android_private:
        candidates.extend([
            os.path.join(android_private, "stockfish"),
            os.path.join(android_private, "app", "stockfish"),
            os.path.join(android_private, "app", "assets", "stockfish"),
        ])

    cwd = Path.cwd()
    candidates.extend([
        str(cwd / "stockfish"),
        str(cwd / "assets" / "stockfish"),
        "/system/bin/stockfish",
        "/usr/games/stockfish",
        "/usr/bin/stockfish",
        "/usr/local/bin/stockfish",
    ])

    for raw_path in candidates:
        if not raw_path:
            continue
        p = Path(raw_path)
        if p.is_file():
            if not os.access(p, os.X_OK):
                try:
                    p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
                except OSError:
                    pass
            if os.access(p, os.X_OK):
                return str(p)
    return None


class ChessTrainerUI(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(orientation="vertical", padding=10, spacing=8, **kwargs)
        self.board = chess.Board()
        self.selected_square: int | None = None
        self.engine: chess.engine.SimpleEngine | None = None
        self.engine_busy = False

        self.status_label = Label(
            text="Starte Schach-Trainer...",
            size_hint_y=None,
            height=48,
            halign="center",
            valign="middle",
        )
        self.status_label.bind(size=self._update_label_wrap)
        self.add_widget(self.status_label)

        self.board_grid = GridLayout(cols=8, rows=8)
        self.square_buttons: dict[int, Button] = {}
        self._build_board()
        self.add_widget(self.board_grid)

        input_row = BoxLayout(size_hint_y=None, height=44, spacing=6)
        self.move_input = TextInput(
            hint_text="UCI-Zug (z. B. e2e4)",
            multiline=False,
        )
        self.move_input.bind(on_text_validate=self._on_submit_move)
        send_btn = Button(text="Ziehen", size_hint_x=0.3)
        send_btn.bind(on_press=self._on_submit_move)
        input_row.add_widget(self.move_input)
        input_row.add_widget(send_btn)
        self.add_widget(input_row)

        action_row = BoxLayout(size_hint_y=None, height=42, spacing=6)
        new_game_btn = Button(text="Neue Partie")
        new_game_btn.bind(on_press=self._reset_game)
        action_row.add_widget(new_game_btn)
        self.add_widget(action_row)

        self._init_engine()
        self._refresh_board()

    def _update_label_wrap(self, instance, value):
        instance.text_size = (value[0], None)

    def _build_board(self):
        # Von Rang 8 (oben) bis Rang 1 (unten), Datei a (links) bis h (rechts)
        for rank in range(7, -1, -1):
            for file in range(8):
                sq = chess.square(file, rank)
                btn = Button(
                    text="",
                    font_size="28sp",
                    background_normal="",
                )
                btn.bind(on_press=lambda _btn, s=sq: self._on_square_press(s))
                self.square_buttons[sq] = btn
                self.board_grid.add_widget(btn)

    def _piece_symbol(self, piece: chess.Piece | None) -> str:
        if piece is None:
            return ""
        symbols = {
            chess.PAWN: ("♙", "♟"),
            chess.KNIGHT: ("♘", "♞"),
            chess.BISHOP: ("♗", "♝"),
            chess.ROOK: ("♖", "♜"),
            chess.QUEEN: ("♕", "♛"),
            chess.KING: ("♔", "♚"),
        }
        white_sym, black_sym = symbols[piece.piece_type]
        return white_sym if piece.color == chess.WHITE else black_sym

    def _refresh_board(self):
        for sq, btn in self.square_buttons.items():
            file = chess.square_file(sq)
            rank = chess.square_rank(sq)
            is_light = (file + rank) % 2 == 1
            if sq == self.selected_square:
                btn.background_color = SELECTED_COLOR
            else:
                btn.background_color = LIGHT_COLOR if is_light else DARK_COLOR
            btn.text = self._piece_symbol(self.board.piece_at(sq))

    def _init_engine(self):
        engine_path = find_stockfish()
        if not engine_path:
            self.status_label.text = (
                "Stockfish nicht gefunden (Android-Binary / STOCKFISH_PATH fehlt)."
            )
            return
        try:
            self.engine = chess.engine.SimpleEngine.popen_uci(engine_path)
            self.status_label.text = "Du spielst Weiß. Wähle einen Zug."
        except (OSError, chess.engine.EngineError) as exc:
            self.engine = None
            self.status_label.text = f"Engine-Start fehlgeschlagen: {exc}"

    def _on_square_press(self, sq: int):
        if self.engine_busy or self.board.is_game_over() or self.board.turn != chess.WHITE:
            return

        piece = self.board.piece_at(sq)
        if self.selected_square is None:
            if piece is not None and piece.color == chess.WHITE:
                self.selected_square = sq
                self._refresh_board()
            return

        if sq == self.selected_square:
            self.selected_square = None
            self._refresh_board()
            return

        # Falls eigenes Feld angeklickt wurde, Auswahl wechseln
        if piece is not None and piece.color == chess.WHITE:
            self.selected_square = sq
            self._refresh_board()
            return

        move = chess.Move(self.selected_square, sq)
        # Automatische Damen-Umwandlung bei Bauernzug auf letzte Reihe
        if (
            self.board.piece_at(self.selected_square)
            and self.board.piece_at(self.selected_square).piece_type == chess.PAWN
            and chess.square_rank(sq) in (0, 7)
        ):
            move = chess.Move(self.selected_square, sq, promotion=chess.QUEEN)

        self.selected_square = None
        self._try_apply_player_move(move)

    def _on_submit_move(self, _instance):
        if self.engine_busy or self.board.is_game_over() or self.board.turn != chess.WHITE:
            return
        raw = self.move_input.text.strip().lower()
        self.move_input.text = ""
        if not raw:
            return
        try:
            move = chess.Move.from_uci(raw)
        except ValueError:
            self.status_label.text = "Ungültiges UCI-Format. Beispiel: e2e4"
            return
        self._try_apply_player_move(move)

    def _try_apply_player_move(self, move: chess.Move):
        if move not in self.board.legal_moves:
            self.status_label.text = f"Illegaler Zug: {move.uci()}"
            self._refresh_board()
            return

        self.board.push(move)
        self._refresh_board()

        if self._check_game_over():
            return

        if self.engine is None:
            self.status_label.text = f"Zug {move.uci()} ausgeführt (keine Engine aktiv)."
            return

        self.engine_busy = True
        self.status_label.text = f"Du: {move.uci()} — Stockfish denkt..."
        Clock.schedule_once(self._play_stockfish_move, 0.05)

    def _play_stockfish_move(self, _dt):
        try:
            if self.engine is None or self.board.is_game_over():
                return
            result = self.engine.play(self.board, chess.engine.Limit(time=ENGINE_TIME))
            if result.move is None:
                self.status_label.text = "Stockfish hat keinen Zug gefunden."
                return
            self.board.push(result.move)
            self._refresh_board()
            if not self._check_game_over():
                self.status_label.text = f"Stockfish: {result.move.uci()} — Du bist dran."
        except (OSError, chess.engine.EngineError) as exc:
            self.status_label.text = f"Engine-Fehler: {exc}"
        finally:
            self.engine_busy = False

    def _check_game_over(self) -> bool:
        if not self.board.is_game_over():
            return False
        outcome = self.board.outcome()
        if outcome is None or outcome.winner is None:
            res = "Remis"
        elif outcome.winner == chess.WHITE:
            res = "Du hast gewonnen"
        else:
            res = "Stockfish hat gewonnen"
        reason = outcome.termination.name if outcome else ""
        self.status_label.text = f"Spielende: {res} ({reason})"
        return True

    def _reset_game(self, _instance):
        if self.engine_busy:
            return
        self.board.reset()
        self.selected_square = None
        self.move_input.text = ""
        self._refresh_board()
        self.status_label.text = (
            "Neue Partie. Du spielst Weiß."
            if self.engine
            else "Neue Partie (ohne Stockfish-Engine)."
        )

    def close_engine(self):
        if self.engine is not None:
            try:
                self.engine.quit()
            except chess.engine.EngineError:
                self.engine.close()
            self.engine = None


class SchachTrainerApp(App):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.root_ui: ChessTrainerUI | None = None

    def build(self):
        self.title = "Schach Trainer"
        self.root_ui = ChessTrainerUI()
        return self.root_ui

    def on_stop(self):
        if self.root_ui is not None:
            self.root_ui.close_engine()


if __name__ == "__main__":
    SchachTrainerApp().run()
