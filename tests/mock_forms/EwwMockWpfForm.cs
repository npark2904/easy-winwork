// 모의 폼(WPF): 평가표(5차 G4)의 "WPF" 줄에 쓰는 시험 대상. 모든 데이터는 가상이다.
// 윈폼(EwwMockWinForm.cs)·Qt(tests/mock_form.py)와 같은 칸·단추·메뉴를 가진다. XAML 없이 코드로만 만든다.
//   EwwMockWpfForm.exe <상태.json> [채움칸 수]
using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Data;
using System.Windows.Threading;

public class Row
{
    public string 품명 { get; set; }
    public string 수량 { get; set; }
    public string 단가 { get; set; }
}

public class MockWindow : Window
{
    string statePath;
    int busy;
    TextBox partner, owner, item, qty, memo;
    ComboBox kind;
    ListBox store;
    CheckBox urgent;
    DatePicker due;
    TextBlock result;
    List<TextBox> fillers = new List<TextBox>();
    Dictionary<string, int> clicks = new Dictionary<string, int>();
    Dictionary<string, int> events = new Dictionary<string, int>();  // 칸마다 프로그램이 받은 '값 바뀜' 이벤트 수
    List<string> passed = new List<string>();  // [칸, 바뀐 값]을 일어난 순서대로
    List<string> saved = new List<string>();
    string last = "";
    DispatcherTimer writer = new DispatcherTimer();
    DispatcherTimer delay = new DispatcherTimer();

    public MockWindow(string path, int busyCount)
    {
        statePath = path; busy = busyCount;
        Title = "거래 입력 - 모의 폼 (WPF)";
        Width = 660; Height = 620; Left = 80; Top = 60;
        WindowStartupLocation = WindowStartupLocation.Manual;
        foreach (string k in new string[] { "조회", "저장", "삭제", "닫기", "내보내기", "끝내기" }) clicks[k] = 0;

        DockPanel root = new DockPanel();
        Menu menu = new Menu();
        MenuItem file = new MenuItem(); file.Header = "파일(_F)";
        MenuItem exp = new MenuItem(); exp.Header = "내보내기"; exp.Click += delegate { clicks["내보내기"]++; };
        MenuItem quit = new MenuItem(); quit.Header = "끝내기"; quit.Click += delegate { clicks["끝내기"]++; };
        file.Items.Add(exp); file.Items.Add(quit); menu.Items.Add(file);
        DockPanel.SetDock(menu, Dock.Top);
        root.Children.Add(menu);

        ScrollViewer scroll = new ScrollViewer(); scroll.VerticalScrollBarVisibility = ScrollBarVisibility.Auto;
        StackPanel body = new StackPanel(); body.Margin = new Thickness(12);
        scroll.Content = body;
        root.Children.Add(scroll);
        Content = root;

        if (busy > 0)
        {
            GroupBox g = new GroupBox(); g.Header = "기타 항목"; g.Margin = new Thickness(0, 0, 0, 8);
            WrapPanel w = new WrapPanel();
            for (int i = 0; i < busy; i++)
            {
                StackPanel cell = new StackPanel(); cell.Orientation = Orientation.Horizontal; cell.Margin = new Thickness(2);
                Label l = new Label(); l.Content = String.Format("항목 {0:000}", i + 1); l.Width = 66;
                TextBox t = new TextBox(); t.Width = 72;
                l.Target = t;
                cell.Children.Add(l); cell.Children.Add(t); w.Children.Add(cell); fillers.Add(t); t.TextChanged += delegate { if (passed.Count < 400) passed.Add("[" + Q("채움칸") + "," + Q("") + "]"); };
            }
            g.Content = w; body.Children.Add(g);
        }

        partner = Field(body, "거래처", "");
        owner = Field(body, "담당자", "김가상");
        item = Field(body, "품명", "");
        qty = Field(body, "수량", "");

        kind = new ComboBox(); kind.Width = 160; kind.HorizontalAlignment = HorizontalAlignment.Left;
        foreach (string s in new string[] { "내수", "수출", "반품" }) kind.Items.Add(s);
        kind.SelectedIndex = 0;
        StackPanel kindRow = Line(body, "구분", kind);
        urgent = new CheckBox(); urgent.Content = "긴급"; urgent.Margin = new Thickness(24, 4, 0, 0); kindRow.Children.Add(urgent);

        store = new ListBox(); store.Width = 160; store.Height = 62; store.HorizontalAlignment = HorizontalAlignment.Left;
        foreach (string s in new string[] { "1창고", "2창고", "3창고" }) store.Items.Add(s);
        Line(body, "창고", store);

        due = new DatePicker(); due.Width = 160; due.SelectedDate = new DateTime(2026, 12, 1); due.HorizontalAlignment = HorizontalAlignment.Left;
        Line(body, "납기일", due);

        memo = new TextBox(); memo.Width = 400; memo.Height = 44; memo.AcceptsReturn = true; memo.TextWrapping = TextWrapping.Wrap;
        Line(body, "비고", memo);

        DataGrid grid = new DataGrid(); grid.AutoGenerateColumns = false; grid.IsReadOnly = true; grid.Width = 400; grid.Height = 110;
        grid.HorizontalAlignment = HorizontalAlignment.Left; grid.CanUserAddRows = false;
        foreach (string c in new string[] { "품명", "수량", "단가" })
        {
            DataGridTextColumn col = new DataGridTextColumn(); col.Header = c; col.Binding = new Binding(c); col.Width = 110; grid.Columns.Add(col);
        }
        List<Row> rows = new List<Row>();
        rows.Add(new Row { 품명 = "원단A", 수량 = "12", 단가 = "3500" });
        rows.Add(new Row { 품명 = "원단B", 수량 = "40", 단가 = "2100" });
        rows.Add(new Row { 품명 = "단추", 수량 = "7", 단가 = "150" });
        grid.ItemsSource = rows;
        Line(body, "품목", grid);

        result = new TextBlock(); result.Text = "결과: -"; result.Margin = new Thickness(84, 6, 0, 6); body.Children.Add(result);

        StackPanel buttons = new StackPanel(); buttons.Orientation = Orientation.Horizontal; buttons.Margin = new Thickness(84, 4, 0, 0);
        foreach (string name in new string[] { "조회", "저장", "삭제", "닫기" })
        {
            Button b = new Button(); b.Content = name; b.Width = 84; b.Height = 28; b.Margin = new Thickness(0, 0, 10, 0);
            string n = name;
            b.Click += delegate { Press(n); };
            buttons.Children.Add(b);
        }
        body.Children.Add(buttons);

        foreach (string k in new string[] { "거래처", "담당자", "품명", "수량", "구분", "창고", "긴급", "납기일", "비고" }) events[k] = 0;
        partner.TextChanged += delegate { Seen("거래처", partner.Text); };
        owner.TextChanged += delegate { Seen("담당자", owner.Text); };
        item.TextChanged += delegate { Seen("품명", item.Text); };
        qty.TextChanged += delegate { Seen("수량", qty.Text); };
        memo.TextChanged += delegate { Seen("비고", memo.Text); };
        kind.SelectionChanged += delegate { Seen("구분", null); };
        store.SelectionChanged += delegate { Seen("창고", null); };
        urgent.Checked += delegate { Seen("긴급", null); };
        urgent.Unchecked += delegate { Seen("긴급", null); };
        due.SelectedDateChanged += delegate { Seen("납기일", null); };
        delay.Interval = TimeSpan.FromSeconds(3);
        delay.Tick += delegate { delay.Stop(); result.Text = "결과: 7건"; };
        writer.Interval = TimeSpan.FromMilliseconds(250);
        writer.Tick += delegate { WriteState(); };
        writer.Start();
        Loaded += delegate { WriteState(); };
    }

    StackPanel Line(StackPanel body, string label, FrameworkElement control)
    {
        StackPanel row = new StackPanel(); row.Orientation = Orientation.Horizontal; row.Margin = new Thickness(0, 3, 0, 3);
        Label l = new Label(); l.Content = label; l.Width = 84; l.Target = control;
        row.Children.Add(l); row.Children.Add(control);
        body.Children.Add(row);
        return row;
    }

    TextBox Field(StackPanel body, string label, string value)
    {
        TextBox t = new TextBox(); t.Text = value; t.Width = 240; t.HorizontalAlignment = HorizontalAlignment.Left;
        Line(body, label, t);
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
        string d = due.SelectedDate.HasValue ? due.SelectedDate.Value.ToString("yyyy-MM-dd") : "";
        return "{" + Q("거래처") + ":" + Q(partner.Text) + "," + Q("담당자") + ":" + Q(owner.Text) + "," + Q("품명") + ":" + Q(item.Text) + ","
            + Q("수량") + ":" + Q(qty.Text) + "," + Q("구분") + ":" + Q(kind.SelectedItem == null ? "" : kind.SelectedItem.ToString()) + ","
            + Q("창고") + ":" + Q(store.SelectedItem == null ? "" : store.SelectedItem.ToString()) + ","
            + Q("긴급") + ":" + (urgent.IsChecked == true ? "true" : "false") + "," + Q("납기일") + ":" + Q(d) + ","
            + Q("비고") + ":" + Q(memo.Text) + "}";
    }

    void WriteState()
    {
        int changed = 0;
        foreach (TextBox t in fillers) if (t.Text.Length > 0) changed++;
        StringBuilder b = new StringBuilder("{");
        b.Append(Q("toolkit")).Append(":").Append(Q("wpf")).Append(",");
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
        Application app = new Application();
        app.Run(new MockWindow(args.Length > 0 ? args[0] : "mock_form_state.json", args.Length > 1 ? int.Parse(args[1]) : 0));
    }
}
