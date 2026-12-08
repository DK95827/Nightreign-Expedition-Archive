// Independent WPF rendering host. Uses the same text geometry as SteamP2PInfo.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Shapes;
using System.Windows.Threading;
using System.Runtime.InteropServices;

namespace NightreignFloating {
// Adjacent text runs: only the four trailing metrics use table columns.
class CompactLine : Panel {
 readonly List<double> widths=new List<double>();
 protected override Size MeasureOverride(Size available){
  widths.Clear();double total=0,height=0;
  foreach(FrameworkElement child in InternalChildren){child.Measure(new Size(double.PositiveInfinity,available.Height));widths.Add(child.DesiredSize.Width);total+=child.DesiredSize.Width;height=Math.Max(height,child.DesiredSize.Height);}
  double excess=Double.IsInfinity(available.Width)?0:Math.Max(0,total-available.Width);
  for(int pass=0;pass<2&&excess>.1;pass++){
   double capacity=0;for(int i=0;i<widths.Count;i++)if(pass==1||Object.Equals(((FrameworkElement)InternalChildren[i]).Tag,true))capacity+=Math.Max(0,widths[i]-24);
   double reduce=Math.Min(excess,capacity);
   if(capacity>0)for(int i=0;i<widths.Count;i++)if(pass==1||Object.Equals(((FrameworkElement)InternalChildren[i]).Tag,true))widths[i]-=reduce*Math.Max(0,widths[i]-24)/capacity;
   excess-=reduce;
  }
  total=0;for(int i=0;i<widths.Count;i++){InternalChildren[i].Measure(new Size(Math.Max(1,widths[i]),available.Height));total+=widths[i];}
  return new Size(Double.IsInfinity(available.Width)?total:Math.Min(total,available.Width),height);
 }
 protected override Size ArrangeOverride(Size finalSize){
  double total=0;foreach(double width in widths)total+=width;double x=0;
  for(int i=0;i<InternalChildren.Count;i++){InternalChildren[i].Arrange(new Rect(x,0,Math.Max(1,widths[i]),finalSize.Height));x+=widths[i];}return finalSize;
 }
}
class OverlayHost : Window {
 static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
 static readonly object OutputLock = new object();
 bool wantedVisible = true; bool positioned = false;bool dragging=false;
 bool anchorRight=true,dragAnchorPending=false;
 double rightGap=32,leftGap=0;
 Rect workArea=SystemParameters.WorkArea;
 Dictionary<string,object> deferredRender;
 Dictionary<string,object> lastRender;
 FrameworkElement detailsTarget;
 readonly List<FrameworkElement> clickTargets=new List<FrameworkElement>();
 bool outline;double outlineWidth=.35;
 public OverlayHost() {
  Title="黑夜君临 · 队友信息"; WindowStyle=WindowStyle.None; ResizeMode=ResizeMode.NoResize;
  AllowsTransparency=true; Background=Brushes.Transparent; Topmost=true; ShowInTaskbar=false; ShowActivated=false;
  SizeToContent=SizeToContent.Height; UseLayoutRounding=true; SnapsToDevicePixels=true;
  SourceInitialized += delegate { HwndSource.FromHwnd(new WindowInteropHelper(this).Handle).AddHook(WindowMessage); };
  SizeChanged+=delegate {if(positioned&&!dragging)FitBounds();};
 }
 IntPtr WindowMessage(IntPtr hwnd,int message,IntPtr wParam,IntPtr lParam,ref bool handled) {
  if(message==0x0084) { // Native caption dragging also works without activating the game overlay.
   long packed=lParam.ToInt64();var point=PointFromScreen(new Point((short)(packed&65535),(short)((packed>>16)&65535)));
   if(IsDetailsAt(point))return IntPtr.Zero;
   handled=true;return new IntPtr(2); // HTCAPTION
  }
  if(message==0x0231)dragging=true;
  if(message==0x0232) {
   workArea=ScreenArea(null);Width=Math.Min(Width,workArea.Width);dragging=false;
   Left=Math.Max(workArea.Left,Math.Min(Left,workArea.Right-Width));
   leftGap=Left-workArea.Left;rightGap=workArea.Right-Left-Width;
   anchorRight=NearestRight(workArea,Left,Width,anchorRight);
   dragAnchorPending=true;FitBounds();
   Emit(new {type="moved",x=(int)Math.Round(Left),y=(int)Math.Round(Top),anchorRight=anchorRight,leftMargin=(int)Math.Round(leftGap),rightMargin=(int)Math.Round(rightGap)});
   var pending=deferredRender??lastRender;deferredRender=null;if(pending!=null)Render(pending);
  }
  return IntPtr.Zero;
 }
 Rect ScreenArea(Dictionary<string,object> data) {
  IntPtr handle=new WindowInteropHelper(this).Handle;
  double sx=System.Windows.Forms.Screen.PrimaryScreen.Bounds.Width/Math.Max(1,SystemParameters.PrimaryScreenWidth);
  double sy=System.Windows.Forms.Screen.PrimaryScreen.Bounds.Height/Math.Max(1,SystemParameters.PrimaryScreenHeight);
  var source=PresentationSource.FromVisual(this);
  if(source!=null&&source.CompositionTarget!=null){var matrix=source.CompositionTarget.TransformToDevice;sx=matrix.M11;sy=matrix.M22;}
  var screen=handle!=IntPtr.Zero?System.Windows.Forms.Screen.FromHandle(handle):System.Windows.Forms.Screen.FromPoint(new System.Drawing.Point((int)((positioned?Left:data==null?100:Number(data,"x",100))*sx),(int)((positioned?Top:data==null?24:Number(data,"y",24))*sy)));
  var area=screen.WorkingArea;return new Rect(area.Left/sx,area.Top/sy,area.Width/sx,area.Height/sy);
 }
 static double Gap(double gap,double areaWidth) {
  double maximum=Math.Max(0,(areaWidth-Math.Min(220,areaWidth))/2);
  return gap>maximum?Math.Min(32,maximum):Math.Max(0,gap);
 }
 static double LeftAt(Rect area,double width,bool right,double gap) {
  return Math.Max(area.Left,Math.Min(right?area.Right-gap-width:area.Left+gap,area.Right-width));
 }
 static bool NearestRight(Rect area,double left,double width,bool previous) {
  double a=left-area.Left,b=area.Right-left-width;return Math.Abs(a-b)<.1?previous:b<a;
 }
 void FitBounds() {
  Left=LeftAt(workArea,Width,anchorRight,anchorRight?rightGap:leftGap);
  double height=ActualHeight>0?ActualHeight:0;
  Top=Math.Max(workArea.Top,Math.Min(Double.IsNaN(Top)?workArea.Top:Top,Math.Max(workArea.Top,workArea.Bottom-height)));
 }
 bool IsDetailsAt(Point point) {
  if(Content==null)return false;
  foreach(var target in clickTargets){Point origin=target.TranslatePoint(new Point(0,0),(UIElement)Content);if(new Rect(origin,new Size(target.ActualWidth,target.ActualHeight)).Contains(point))return true;}
  return false;
 }
 static void Emit(object value) { lock(OutputLock) { Console.WriteLine(Json.Serialize(value)); Console.Out.Flush(); } }
 static object Get(Dictionary<string,object> d,string key,object fallback) { object v;return d.TryGetValue(key,out v)?v:fallback; }
 static double Number(Dictionary<string,object> d,string key,double fallback) { try {return Convert.ToDouble(Get(d,key,fallback),CultureInfo.InvariantCulture);}catch{return fallback;} }
 static bool Flag(Dictionary<string,object> d,string key,bool fallback) { try{return Convert.ToBoolean(Get(d,key,fallback));}catch{return fallback;} }
 static Brush Color(string value) {return new SolidColorBrush((System.Windows.Media.Color)ColorConverter.ConvertFromString(value));}
 static double Alpha(Dictionary<string,object> settings,string key,double fallback) {return Math.Max(0,Math.Min(1,Number(settings,key,fallback)));}
 OverlayTextBlock Text(string value,double size,double alpha) {
  return new OverlayTextBlock {Text=value,Typeface="Segoe UI, "+size.ToString(CultureInfo.InvariantCulture)+"pt",Fill=Brushes.White,Stroke=outline?Brushes.Black:Brushes.Transparent,StrokeThickness=outline?outlineWidth:0,TextTrimming=TextTrimming.CharacterEllipsis,TextWrapping=TextWrapping.NoWrap,Opacity=alpha,Margin=new Thickness(4,0,4,0),VerticalAlignment=VerticalAlignment.Center};
 }
 static double TextWidth(string text,double size) {
  return new FormattedText(text,CultureInfo.InvariantCulture,FlowDirection.LeftToRight,new Typeface("Segoe UI"),size,Brushes.White,1).WidthIncludingTrailingWhitespace;
 }
 Border Click(OverlayTextBlock text,object message) {
  var box=new Border{Child=text,Background=Brushes.Transparent,Cursor=Cursors.Hand,Focusable=false,ToolTip=text.Text};clickTargets.Add(box);
  box.MouseLeftButtonDown+=delegate(object sender,MouseButtonEventArgs e){e.Handled=true;};
  box.MouseLeftButtonUp+=delegate(object sender,MouseButtonEventArgs e){e.Handled=true;Emit(message);};return box;
 }
 public void Render(Dictionary<string,object> data) {
  if(dragging){deferredRender=data;return;}
  lastRender=data;
  var settings=Get(data,"settings",new Dictionary<string,object>()) as Dictionary<string,object>;
  if(settings==null)settings=new Dictionary<string,object>();outline=Flag(settings,"overlayOutline",false);outlineWidth=Math.Max(0,Math.Min(2,Number(settings,"overlayOutlineWidth",.35)));clickTargets.Clear();
  workArea=ScreenArea(data);
  bool requestedRight=Flag(settings,"overlayAnchorRight",true);
  if(!settings.ContainsKey("overlayAnchorRight")&&settings.ContainsKey("overlayRightMargin")&&data.ContainsKey("x"))requestedRight=Number(settings,"overlayRightMargin",32)<=Math.Max(0,Number(data,"x",workArea.Left)-workArea.Left);
  double requestedGap=Gap(Number(settings,requestedRight?"overlayRightMargin":"overlayLeftMargin",requestedRight?32:Math.Max(0,Number(data,"x",workArea.Left)-workArea.Left)),workArea.Width);
  if(!dragAnchorPending){anchorRight=requestedRight;if(anchorRight)rightGap=requestedGap;else leftGap=requestedGap;}
  else if(requestedRight==anchorRight&&Math.Abs(requestedGap-(anchorRight?rightGap:leftGap))<1)dragAnchorPending=false;
  rightGap=Gap(rightGap,workArea.Width);leftGap=Gap(leftGap,workArea.Width);
  var rows=Get(data,"rows",new object[0]) as IEnumerable;
  var people=new List<object[]>();if(rows!=null)foreach(var row in rows){var a=row as object[];if(a!=null&&a.Length>=3)people.Add(a);}
  string title=Convert.ToString(Get(data,"title","最近一场"));
  double font=Math.Max(10,Math.Min(32,Number(settings,"overlayFontSize",20.25)));
  double second=Math.Max(10,font-2),textAlpha=Alpha(settings,"overlayTextOpacity",1),barAlpha=Alpha(settings,"overlayBarOpacity",1),bgAlpha=Alpha(settings,"overlayBackgroundOpacity",.35);
  var metricWidths=new Dictionary<string,double>();var metricOrder=new List<string>();
  double measured=TextWidth(title,14)+68;
  foreach(var a in people){
   var meta=a.Length>4?a[4] as Dictionary<string,object>:null;
   double left=TextWidth(Convert.ToString(a[1]),font);
   if(meta==null)left=Math.Max(left,TextWidth(Convert.ToString(a[2]),second));
   else {
    double summary=0;foreach(Dictionary<string,object> part in (IEnumerable)Get(meta,"parts",new object[0]))summary+=Math.Min(220,TextWidth(Convert.ToString(Get(part,"text","")),second))+10;
    left=Math.Max(left,summary);
    foreach(Dictionary<string,object> metric in (IEnumerable)Get(meta,"metrics",new object[0])){
     if(String.IsNullOrWhiteSpace(Convert.ToString(Get(metric,"text",""))))continue;
     string key=Convert.ToString(metric["key"]);if(!metricWidths.ContainsKey(key)){metricWidths[key]=0;metricOrder.Add(key);}
     string sample=key=="playtime"?"9999.9h":key=="quality"?"0.99":"999.9";
     metricWidths[key]=Math.Max(metricWidths[key],Math.Max(TextWidth(sample,second),TextWidth(Convert.ToString(metric["text"]),second))*1.22+12);
    }
   }
   measured=Math.Max(measured,left+32);
  }
  double metricTotal=0;foreach(var value in metricWidths.Values)metricTotal+=value;
  double minimum=Math.Min(220,workArea.Width),space=workArea.Width-(anchorRight?rightGap:leftGap);
  Width=Math.Min(Math.Min(Math.Max(minimum,Number(data,"maxWidth",760)),space),Math.Max(minimum,measured+metricTotal));
  // Preserve trailing numbers within narrow windows, then shorten the left text.
  double metricFont=second,budget=Math.Max(1,Width-116);
  if(metricTotal>budget&&metricOrder.Count>0){
   double fixedSpace=12*metricOrder.Count,ratio=Math.Max(.01,(budget-fixedSpace)/Math.Max(1,metricTotal-fixedSpace));
   metricFont=second*ratio;
   foreach(string key in metricOrder)metricWidths[key]=12+(metricWidths[key]-12)*ratio;
  }
  var panel=new StackPanel{Margin=new Thickness(4,3,4,4)};
  var background=new Border{Background=new SolidColorBrush(System.Windows.Media.Color.FromArgb((byte)Math.Round(bgAlpha*255),17,27,38)),Child=panel};
  var header=new Grid{Margin=new Thickness(3,0,3,3),Background=new SolidColorBrush(System.Windows.Media.Color.FromArgb(1,17,27,38)),Cursor=Cursors.SizeAll};
  var heading=Text(title,14,textAlpha);heading.HorizontalAlignment=HorizontalAlignment.Left;
  bool showDetails=Flag(data,"showDetails",true);detailsTarget=null;
  if(showDetails){var link=Click(heading,new{type="details"});link.HorizontalAlignment=HorizontalAlignment.Left;detailsTarget=link;header.Children.Add(link);}else header.Children.Add(heading);
  panel.Children.Add(header);
  foreach(var a in people){
   int roster=0;try{roster=Convert.ToInt32(a[0]);}catch{}
   var card=new Grid{Margin=new Thickness(3,2,3,2)};card.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(2)});card.ColumnDefinitions.Add(new ColumnDefinition());card.RowDefinitions.Add(new RowDefinition{Height=GridLength.Auto});card.RowDefinitions.Add(new RowDefinition{Height=GridLength.Auto});
   foreach(var key in metricOrder)card.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(metricWidths[key])});
   string color=roster==1?"#62b8ef":roster==2?"#8fbd71":roster==3?"#e87973":"#748497";
   var stripe=new Rectangle{Fill=Color(color),Opacity=barAlpha,Margin=new Thickness(0,3,0,3)};Grid.SetRowSpan(stripe,2);card.Children.Add(stripe);
   var lines=new StackPanel{Margin=new Thickness(5,0,0,0),ClipToBounds=true};
   var meta=a.Length>4?a[4] as Dictionary<string,object>:null;
   var firstLine=Text(Convert.ToString(a[1]),font,textAlpha);firstLine.ToolTip=firstLine.Text;firstLine.TextAlignment=TextAlignment.Left;lines.Children.Add(firstLine);
   if(meta==null)lines.Children.Add(Text(Convert.ToString(a[2]),second,textAlpha));
   else {
    var summary=new CompactLine{ClipToBounds=true};
    foreach(Dictionary<string,object> part in (IEnumerable)Get(meta,"parts",new object[0])){
     string value=Convert.ToString(Get(part,"text",""));string action=Convert.ToString(Get(part,"action",""));
     bool flexible=action!="encounters"&&!(value.Contains("CE"))&&!(value.Contains("好友"));
     var text=Text(value,second,textAlpha);text.ToolTip=value;
     FrameworkElement element=text;
     if(action=="steam"||action=="encounters")element=Click(text,new{type="action",action=action,steamId=Convert.ToString(Get(part,"steamId",""))});
     element.Tag=flexible;summary.Children.Add(element);
    }
    summary.Margin=new Thickness(5,0,0,0);summary.VerticalAlignment=VerticalAlignment.Top;
     Grid.SetRow(summary,1);Grid.SetColumn(summary,1);Grid.SetColumnSpan(summary,metricOrder.Count+1);card.Children.Add(summary);
    foreach(Dictionary<string,object> metric in (IEnumerable)Get(meta,"metrics",new object[0])){
     if(!metricWidths.ContainsKey(Convert.ToString(metric["key"])))continue;
     var cell=Text(Convert.ToString(metric["text"]),metricFont,textAlpha);cell.Fill=Color(Convert.ToString(Get(metric,"color","#ffffff")));cell.VerticalAlignment=VerticalAlignment.Top;cell.Width=Math.Max(1,metricWidths[Convert.ToString(metric["key"])]-8);cell.TextAlignment=TextAlignment.Right;cell.TextTrimming=TextTrimming.None;cell.ToolTip=Convert.ToString(Get(metric,"label",""))+" "+Convert.ToString(metric["text"]);
     Grid.SetColumn(cell,metricOrder.IndexOf(Convert.ToString(metric["key"]))+2);card.Children.Add(cell);
    }
   }
   Grid.SetColumn(lines,1);card.Children.Add(lines);panel.Children.Add(card);
  }
  Content=background;
  if(!positioned){Top=Math.Max(workArea.Top,Number(data,"y",24));positioned=true;}
  FitBounds();
  wantedVisible=Flag(data,"visible",wantedVisible);if(wantedVisible&&!IsVisible)Show();if(!wantedVisible&&IsVisible)Hide();
  Emit(new{type="rendered",width=Width,height=ActualHeight,x=Left,y=Top,fontSize=font,renderer="SteamP2PInfo WPF text geometry"});
 }
 public void Command(Dictionary<string,object> data) {
  string command=Convert.ToString(Get(data,"command","render"));
  if(command=="close"){Close();return;}
  if(command=="visibility"){wantedVisible=Flag(data,"visible",true);if(wantedVisible)Show();else Hide();return;}
  Render(data);
 }
 static int SelfTest(string dest) {
  var window=new OverlayHost();
  var command=new Dictionary<string,object> {{"title","进行中对局"},{"visible",false},{"maxWidth",700},{"rows",new object[]{new object[]{1,"战技追 · 完美CE","Steam：测试账号 · 同场 8 次 · 很团队",false},new object[]{3,"兽爪蜗","Steam：P2P 字体与描边测试",false}}},{"settings",new Dictionary<string,object>{{"overlayBackgroundOpacity",0},{"overlayTextOpacity",1},{"overlayBarOpacity",.5},{"overlayOutline",true}}}};
  command["rows"]=Json.DeserializeObject(@"[[1,""垃圾王战技执 · 完美CE"","""",false,{""parts"":[{""text"":""WhiteFox"",""action"":""steam"",""steamId"":""76561198000000001""},{""text"":""同场 8 次"",""action"":""encounters"",""steamId"":""76561198000000001""},{""text"":""大佬，很团队的玩家标注，专门写得很长很长很长""}],""metrics"":[{""key"":""playtime"",""text"":""1234.5h""},{""key"":""etwPing"",""text"":""45"",""color"":""#00bfff""},{""key"":""etwJitter"",""text"":""6.2""},{""key"":""quality"",""text"":""0.94"",""color"":""#ffffff""}]}],[3,""兽爪蜗"","""",false,{""parts"":[{""text"":""Another player"",""action"":""steam"",""steamId"":""76561198000000002""},{""text"":""非法CE""}],""metrics"":[{""key"":""playtime"",""text"":""""},{""key"":""etwPing"",""text"":""210"",""color"":""#cd5c5c""},{""key"":""etwJitter"",""text"":""25.3""},{""key"":""quality"",""text"":""0.80"",""color"":""#ffffff""}]}]]");
  string completeRows=Json.Serialize(command["rows"]);
  window.Render(command);var content=(FrameworkElement)window.Content;content.Measure(new Size(window.Width,1000));content.Arrange(new Rect(0,0,window.Width,content.DesiredSize.Height));content.UpdateLayout();
  if(((Border)content).Background.Opacity!=1||((SolidColorBrush)((Border)content).Background).Color.A!=0)throw new Exception("Background alpha test failed");
  var testPanel=(StackPanel)((Border)content).Child;var testHeader=(Grid)testPanel.Children[0];
  if(!(testHeader.Children[0] is Border))throw new Exception("Title must be clickable plain text");
  var detailsElement=(FrameworkElement)testHeader.Children[0];
  if(!window.IsDetailsAt(detailsElement.TranslatePoint(new Point(detailsElement.ActualWidth/2,detailsElement.ActualHeight/2),content)))throw new Exception("Title must remain clickable");
  var headingText=(OverlayTextBlock)((Border)testHeader.Children[0]).Child;
  if(headingText.StrokeThickness!=.35)throw new Exception("Outline must be thin P2P geometry");
  if(headingText.Opacity!=1)throw new Exception("Text opacity test failed");
  var testCard=(Grid)testPanel.Children[1];if(((UIElement)testCard.Children[0]).Opacity!=.5)throw new Exception("Color bar opacity test failed");
  var secondCard=(Grid)testPanel.Children[2];
  if(testCard.ColumnDefinitions.Count!=6||window.clickTargets.Count!=4)throw new Exception("Metric columns and click targets missing");
  for(int i=2;i<6;i++)if(testCard.ColumnDefinitions[i].Width!=secondCard.ColumnDefinitions[i].Width)throw new Exception("Metric columns must align");
  CompactLine summary=null;foreach(UIElement item in testCard.Children){summary=item as CompactLine;if(summary!=null)break;}
  if(summary==null||Grid.GetRow(summary)!=1||Grid.GetColumnSpan(summary)!=5)throw new Exception("Summary must use the free area under metric columns");
  if(Grid.GetRowSpan((UIElement)testCard.Children[0])!=2)throw new Exception("Color bar must span both text rows");
  if(((OverlayTextBlock)((StackPanel)testCard.Children[testCard.Children.Count-1]).Children[0]).TextAlignment!=TextAlignment.Left)throw new Exception("Player information must align left");
  if(!String.IsNullOrEmpty(dest)) {var bmp=new RenderTargetBitmap((int)Math.Ceiling(window.Width),(int)Math.Ceiling(content.ActualHeight),96,96,PixelFormats.Pbgra32);bmp.Render(content);var encoder=new PngBitmapEncoder();encoder.Frames.Add(BitmapFrame.Create(bmp));using(var output=File.Create(dest))encoder.Save(output);}
  double fullWidth=window.Width;
  foreach(object[] row in (IEnumerable)command["rows"])
   foreach(Dictionary<string,object> metric in (IEnumerable)((Dictionary<string,object>)row[4])["metrics"])metric["text"]="";
  window.Render(command);
  var emptyMetricsCard=(Grid)((StackPanel)((Border)window.Content).Child).Children[1];
  if(emptyMetricsCard.ColumnDefinitions.Count!=2||window.Width>=fullWidth)throw new Exception("Unknown metric columns must disappear and release width");
  command["showDetails"]=false;window.Render(command);
  var compactHeader=(Grid)((StackPanel)((Border)window.Content).Child).Children[0];
  if(compactHeader.Children.Count!=1||window.detailsTarget!=null)throw new Exception("Listener overlay must omit redundant details");
  var anchorSettings=(Dictionary<string,object>)command["settings"];anchorSettings["overlayAnchorRight"]=true;anchorSettings["overlayRightMargin"]=32;
  window.Render(command);double right=window.Left+window.Width;
  command["rows"]=new object[0];command["title"]="短内容";window.Render(command);
  if(Math.Abs(window.Left+window.Width-right)>.1||Math.Abs(right-(SystemParameters.WorkArea.Right-32))>.1)throw new Exception("Changing content width must preserve right margin");
  var restored=new OverlayHost();anchorSettings["overlayRightMargin"]=120;command["y"]=58;restored.Render(command);
  if(Math.Abs(restored.Left+restored.Width-(SystemParameters.WorkArea.Right-120))>.1||Math.Abs(restored.Top-58)>.1)throw new Exception("Saved right margin and vertical position must restore");restored.Close();
  anchorSettings["overlayAnchorRight"]=false;anchorSettings["overlayLeftMargin"]=40;
  command["rows"]=new object[0];window.Render(command);double pinnedLeft=window.Left;
  command["rows"]=Json.DeserializeObject(completeRows);window.Render(command);
  if(Math.Abs(window.Left-pinnedLeft)>.1||window.Left<window.workArea.Left||window.Left+window.Width>window.workArea.Right+.1)throw new Exception("Left-pinned growth must stay within the work area");
  command["maxWidth"]=320;window.Render(command);
  var narrow=(Grid)((StackPanel)((Border)window.Content).Child).Children[1];double columns=0;
  for(int i=2;i<narrow.ColumnDefinitions.Count;i++)columns+=narrow.ColumnDefinitions[i].Width.Value;
  if(columns>window.Width-100)throw new Exception("Metrics must fit narrow windows");
  foreach(UIElement item in narrow.Children){var cell=item as OverlayTextBlock;if(cell==null)continue;
   using(var face=(System.Drawing.Font)System.ComponentModel.TypeDescriptor.GetConverter(typeof(System.Drawing.Font)).ConvertFromInvariantString(cell.Typeface))if(TextWidth(cell.Text,face.SizeInPoints)>cell.Width+.1)throw new Exception("Numeric text must not be clipped");
  }
  var area=new Rect(-1920,30,1920,1050);
  if(NearestRight(area,-1900,400,true)||!NearestRight(area,-420,400,false))throw new Exception("Nearest edge selection must work on either monitor side");
  if(LeftAt(area,760,true,9999)<area.Left||LeftAt(area,760,false,9999)+760>area.Right)throw new Exception("Extreme saved positions must be clamped");
  // Dragging must not resize under the pointer; replay the newest contents
  // after choosing the nearest edge, even before the parent saves preferences.
  bool handled=false;window.Left=window.workArea.Right-window.Width-25;
  window.WindowMessage(IntPtr.Zero,0x0231,IntPtr.Zero,IntPtr.Zero,ref handled);
  double draggingWidth=window.Width;command["rows"]=new object[0];command["maxWidth"]=760;window.Render(command);
  if(window.Width!=draggingWidth)throw new Exception("Content updates must wait until dragging ends");
  window.WindowMessage(IntPtr.Zero,0x0232,IntPtr.Zero,IntPtr.Zero,ref handled);
  if(!window.anchorRight||Math.Abs(window.Left+window.Width-(window.workArea.Right-25))>.1)throw new Exception("Right-side drag must pin the right edge");
  window.Render(command);
  if(!window.anchorRight)throw new Exception("Stale parent settings must not undo a drag");
  anchorSettings["overlayAnchorRight"]=true;anchorSettings["overlayRightMargin"]=25;window.Render(command);
  window.Left=window.workArea.Left+30;window.WindowMessage(IntPtr.Zero,0x0231,IntPtr.Zero,IntPtr.Zero,ref handled);
  command["rows"]=Json.DeserializeObject(completeRows);window.Render(command);
  window.WindowMessage(IntPtr.Zero,0x0232,IntPtr.Zero,IntPtr.Zero,ref handled);
  if(window.anchorRight||Math.Abs(window.Left-(window.workArea.Left+30))>.1)throw new Exception("Left-side drag must pin the left edge");
  var legacy=new OverlayHost();var legacyData=new Dictionary<string,object>{{"title","旧位置"},{"visible",false},{"x",30},{"rows",Json.DeserializeObject(completeRows)},{"settings",new Dictionary<string,object>{{"overlayRightMargin",900}}}};
  legacy.Render(legacyData);
  if(legacy.anchorRight||Math.Abs(legacy.Left-(legacy.workArea.Left+30))>.1)throw new Exception("Old left-side positions must migrate to left anchoring");legacy.Close();
  window.Close();Console.WriteLine("PASS");return 0;
 }
 [STAThread] public static int Main(string[] args) {
  Console.InputEncoding=new UTF8Encoding(false);Console.OutputEncoding=new UTF8Encoding(false);
  if(args.Length>0&&args[0]=="--self-test")return SelfTest(args.Length>1?args[1]:null);
  var app=new Application();var window=new OverlayHost();app.MainWindow=window;window.Closed+=delegate {Console.Error.WriteLine("window-closed");};
  int parent=0;if(args.Length==2&&args[0]=="--parent-pid")Int32.TryParse(args[1],out parent);
  Console.Error.WriteLine("start parent="+parent.ToString()+" pid="+Process.GetCurrentProcess().Id.ToString());
  var reader=new Thread(delegate() {
   try {string line;while((line=Console.ReadLine())!=null) {var parsed=new JavaScriptSerializer().DeserializeObject(line) as Dictionary<string,object>;if(parsed==null)continue;var command=parsed;app.Dispatcher.BeginInvoke(new Action(delegate {try{window.Command(command);}catch(Exception e){Emit(new {type="error",error=e.Message});}}));}}
   finally {Console.Error.WriteLine("stdin-eof");app.Dispatcher.BeginInvoke(new Action(delegate {app.Shutdown();}));}
  });reader.IsBackground=true;reader.Start();app.Run();return 0;
 }
}
}
