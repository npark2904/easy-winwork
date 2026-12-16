// 모의 폼(윈폼): 평가표(5차 G4)의 "윈폼" 줄에 쓰는 시험 대상. 모든 데이터는 가상이다.
// 같은 칸·단추·메뉴를 가진 폼이 WPF(EwwMockWpfForm.cs)와 Qt(tests/mock_form.py)에도 있다.
//   EwwMockWinForm.exe <상태.json> [채움칸 수]
// 채움칸 수를 주면 진짜 칸 앞에 "항목 001"… 칸을 그만큼 만든다(컨트롤이 수백 개인 창).
// 상태(칸 값, 단추·메뉴를 누른 횟수, 저장한 것)는 바뀔 때마다 JSON 파일에 쓴다(시험 판정용).
using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Text;
using System.Windows.Forms;

public class MockForm : Form
{
    string statePath;
    int busy;
    TextBox partner, owner, item, qty, memo;
    ComboBox kind;
    ListBox store;
    CheckBox urgent;
    DateTimePicker due;
    ListView table;
    Label result;
    List<TextBox> fillers = new List<TextBox>();
    Dictionary<string, int> clicks = new Dictionary<string, int>();
    Dictionary<string, int> events = new Dictionary<string, int>();  // 칸마다 프로그램이 받은 '값 바뀜' 이벤트 수
    List<string> passed = new List<string>();  // [칸, 바뀐 값]을 일어난 순서대로
    List<string> saved = new List<string>();
    string last = "";
    Timer writer = new Timer();
    Timer delay = new Timer();

    public MockForm(string path, int busyCount)
    {
        statePath = path; busy = busyCount;
        Text = "거래 입력 - 모의 폼 (윈폼)";
        ClientSize = new Size(640, 560);
        StartPosition = FormStartPosition.Manual;
        Location = new Point(80, 60);
        Font = new Font("맑은 고딕", 9f);
        foreach (string k in new string[] { "조회", "저장", "삭제", "닫기", "내보내기", "끝내기" }) clicks[k] = 0;

        MenuStrip menu = new MenuStrip();
        ToolStripMenuItem file = new ToolStripMenuItem("파일(&F)");
        file.DropDownItems.Add(new ToolStripMenuItem("내보내기", null, delegate { clicks["내보내기"]++; }));
        file.DropDownItems.Add(new ToolStripMenuItem("끝내기", null, delegate { clicks["끝내기"]++; }));
        menu.Items.Add(file);
        MainMenuStrip = menu;

        Panel body = new Panel();
        body.Location = new Point(0, 26); body.Size = new Size(640, 534);
        body.Anchor = AnchorStyles.Top | AnchorStyles.Bottom | AnchorStyles.Left | AnchorStyles.Right;
        body.AutoScroll = true;
        Controls.Add(body);
        Controls.Add(menu);

        int y = 10;
        if (busy > 0)
        {
            GroupBox g = new GroupBox(); g.Text = "기타 항목"; g.Location = new Point(10, y);
            int rows = (busy + 3) / 4;
            g.Size = new Size(600, 24 + rows * 26);
            for (int i = 0; i < busy; i++)
            {
                Label l = new Label(); l.Text = String.Format("항목 {0:000}", i + 1); l.AutoSize = false;
                l.Location = new Point(8 + (i % 4) * 148, 22 + (i / 4) * 26); l.Size = new Size(62, 20);
                TextBox t = new TextBox(); t.Location = new Point(72 + (i % 4) * 148, 19 + (i / 4) * 26); t.Size = new Size(72, 22);
                g.Controls.Add(l); g.Controls.Add(t); fillers.Add(t); t.TextChanged += delegate { if (passed.Count < 400) passed.Add("[" + Q("채움칸") + "," + Q("") + "]"); };
            }
            body.Controls.Add(g);
            y += g.Height + 10;
        }

        partner = Field(body, "거래처", ref y, "");
        owner = Field(body, "담당자", ref y, "김가상");
        item = Field(body, "품명", ref y, "");
        qty = Field(body, "수량", ref y, "");

        AddLabel(body, "구분", y);
        kind = new ComboBox(); kind.DropDownStyle = ComboBoxStyle.DropDownList; kind.Items.AddRange(new object[] { "내수", "수출", "반품" });
        kind.SelectedIndex = 0; kind.Location = new Point(100, y); kind.Size = new Size(160, 24); body.Controls.Add(kind);
        urgent = new CheckBox(); urgent.Text = "긴급"; urgent.Location = new Point(290, y); urgent.Size = new Size(80, 24); body.Controls.Add(urgent);
        y += 32;

        AddLabel(body, "창고", y);
        store = new ListBox(); store.Items.AddRange(new object[] { "1창고", "2창고", "3창고" });
        store.Location = new Point(100, y); store.Size = new Size(160, 56); body.Controls.Add(store);
        y += 64;

        AddLabel(body, "납기일", y);
        due = new DateTimePicker(); due.Format = DateTimePickerFormat.Custom; due.CustomFormat = "yyyy-MM-dd";
        due.Value = new DateTime(2026, 12, 1); due.Location = new Point(100, y); due.Size = new Size(160, 24); body.Controls.Add(due);
        y += 32;

        AddLabel(body, "비고", y);
        memo = new TextBox(); memo.Multiline = true; memo.Location = new Point(100, y); memo.Size = new Size(400, 44); body.Controls.Add(memo);
        y += 52;

        AddLabel(body, "품목", y);
        table = new ListView(); table.View = View.Details; table.FullRowSelect = true; table.GridLines = true;
        table.Columns.Add("품명", 140); table.Columns.Add("수량", 80); table.Columns.Add("단가", 80);
        table.Items.Add(new ListViewItem(new string[] { "원단A", "12", "3500" }));
        table.Items.Add(new ListViewItem(new string[] { "원단B", "40", "2100" }));
        table.Items.Add(new ListViewItem(new string[] { "단추", "7", "150" }));
        table.Location = new Point(100, y); table.Size = new Size(400, 92); body.Controls.Add(table);
        y += 100;

        result = new Label(); result.Text = "결과: -"; result.Location = new Point(100, y); result.Size = new Size(300, 20); body.Controls.Add(result);
        y += 28;

        int x = 100;
        foreach (string name in new string[] { "조회", "저장", "삭제", "닫기" })
        {
            Button b = new Button(); b.Text = name; b.Location = new Point(x, y); b.Size = new Size(84, 28);
            string n = name;
            b.Click += delegate { Press(n); };
            body.Controls.Add(b); x += 94;
        }

        foreach (string k in new string[] { "거래처", "담당자", "품명", "수량", "구분", "창고", "긴급", "납기일", "비고" }) events[k] = 0;
        partner.TextChanged += delegate { Seen("거래처", partner.Text); };
        owner.TextChanged += delegate { Seen("담당자", owner.Text); };
        item.TextChanged += delegate { Seen("품명", item.Text); };
        qty.TextChanged += delegate { Seen("수량", qty.Text); };
        memo.TextChanged += delegate { Seen("비고", memo.Text); };
        kind.SelectedIndexChanged += delegate { Seen("구분", null); };
        store.SelectedIndexChanged += delegate { Seen("창고", null); };
        urgent.CheckedChanged += delegate { Seen("긴급", null); };
        due.ValueChanged += delegate { Seen("납기일", null); };
        delay.Interval = 3000;
        delay.Tick += delegate { delay.Stop(); result.Text = "결과: 7건"; };
        writer.Interval = 250;
        writer.Tick += delegate { WriteState(); };
        writer.Start();
        Shown += delegate { WriteState(); };
    }

    void AddLabel(Panel p, string text, int y)
    {
        Label l = new Label(); l.Text = text; l.Location = new Point(20, y + 3); l.Size = new Size(70, 20); p.Controls.Add(l);
    }

    TextBox Field(Panel p, string label, ref int y, string value)
    {
        AddLabel(p, label, y);
        TextBox t = new TextBox(); t.Text = value; t.Location = new Point(100, y); t.Size = new Size(240, 24); p.Controls.Add(t);
        y += 32;
        return t;
    }

    void Seen(string name, string value)  // 칸의 값이 바뀌었다: 횟수와 거쳐 간 값을 남긴다(도중에 잘못 넣었다 지운 것을 세려고)
    {
        events[name]++;
        if (passed.Count < 400) passed.Add("[" + Q(name) + "," + (value == null ? "null" : Q(value)) + "]");
    }

    void Press(string name)
    {
        clicks[name]++;
        if (name == "조회") { result.Text = "결과: 조회 중…"; delay.Stop(); delay.Start(); }
        if (name == "저장") saved.Add(FieldsJson());
    }

    static string Q(string s)
    {
        StringBuilder b = new StringBuilder("\"");
        foreach (char c in s ?? "")
        {
            if (c == '"' || c == '\\') b.Append('\\').Append(c);
            else if (c == '\n') b.Append("\\n");
            else if (c == '\r') b.Append("\\r");
            else if (c == '\t') b.Append("\\t");
            else if (c < 32) b.Append(' ');
            else b.Append(c);
        }
        return b.Append('"').ToString();
    }

    string FieldsJson()
    {
        return "{" + Q("거래처") + ":" + Q(partner.Text) + "," + Q("담당자") + ":" + Q(owner.Text) + "," + Q("품명") + ":" + Q(item.Text) + ","
            + Q("수량") + ":" + Q(qty.Text) + "," + Q("구분") + ":" + Q(kind.Text) + "," + Q("창고") + ":" + Q(store.SelectedItem == null ? "" : store.SelectedItem.ToString()) + ","
            + Q("긴급") + ":" + (urgent.Checked ? "true" : "false") + "," + Q("납기일") + ":" + Q(due.Value.ToString("yyyy-MM-dd")) + ","
            + Q("비고") + ":" + Q(memo.Text) + "}";
    }

    void WriteState()
    {
        int changed = 0;
        foreach (TextBox t in fillers) if (t.Text.Length > 0) changed++;
        StringBuilder b = new StringBuilder("{");
        b.Append(Q("toolkit")).Append(":").Append(Q("winforms")).Append(",");
        b.Append(Q("fields")).Append(":").Append(FieldsJson()).Append(",");
        b.Append(Q("filler")).Append(":").Append(busy).Append(",");
        b.Append(Q("filler_changed")).Append(":").Append(changed).Append(",");
        b.Append(Q("clicks")).Append(":{");
        bool first = true;
        foreach (KeyValuePair<string, int> kv in clicks) { if (!first) b.Append(","); first = false; b.Append(Q(kv.Key)).Append(":").Append(kv.Value); }
        b.Append("},");
        b.Append(Q("events")).Append(":{");
        first = true;
        foreach (KeyValuePair<string, int> kv in events) { if (!first) b.Append(","); first = false; b.Append(Q(kv.Key)).Append(":").Append(kv.Value); }
        b.Append("},");
        b.Append(Q("passed")).Append(":[").Append(String.Join(",", passed.ToArray())).Append("],");
        b.Append(Q("saved")).Append(":[").Append(String.Join(",", saved.ToArray())).Append("],");
        b.Append(Q("result")).Append(":").Append(Q(result.Text)).Append("}");
        string s = b.ToString();
        if (s == last) return;
        try { File.WriteAllText(statePath + ".tmp", s, new UTF8Encoding(false)); File.Copy(statePath + ".tmp", statePath, true); last = s; }
        catch (IOException) { }
    }

    [STAThread]
    public static void Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.Run(new MockForm(args.Length > 0 ? args[0] : "mock_form_state.json", args.Length > 1 ? int.Parse(args[1]) : 0));
    }
}
