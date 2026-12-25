# The ExifTool configuration of the Immich job workers (immich.yaml).
#
# Nikon cameras write the date of a video in local time, and the time zone in a
# different tag. Immich reads a video date without a zone as UTC and then adds
# the zone, so the video is wrong by the offset of the zone. The tag below is
# the same date with its zone. Immich uses SubSecDateTimeOriginal before all
# other dates.
#
# CAUTION: Keep "Override => 0". Without it, this tag replaces the tag with the
# same name that ExifTool makes for photos.
use strict;
use POSIX ();

%Image::ExifTool::UserDefined = (
    'Image::ExifTool::Composite' => {
        SubSecDateTimeOriginal => {
            Override => 0,
            Groups   => { 2 => 'Time' },
            # Only the videos have this tag. Nikon photos do not.
            Require  => { 0 => 'Nikon:DateTimeOriginal' },
            Desire   => {
                1 => 'Nikon:TimeZone',
                2 => 'Nikon:DaylightSavings',
                3 => 'GeolocationTimeZone',
            },
            # No result if a value is missing: Immich then continues as it does
            # without this file.
            ValueConv => sub {
                my ($date, $zone, $dst, $place) = @{ $_[0] };
                my ($year, $mon, $day, $hour, $min, $sec) =
                    $date =~ /^([12]\d{3}):(\d\d):(\d\d) (\d\d):(\d\d):(\d\d)$/ or return undef;

                my $offset;    # from UTC, in minutes
                if (defined $zone) {
                    # The zone of the camera: minutes, or +hh:mm.
                    $offset = $zone =~ /^([-+])(\d\d):(\d\d)$/ ? "${1}1" * ($2 * 60 + $3) : $zone;
                    return undef unless $offset =~ /^-?\d+$/;
                    $offset += 60 if $dst and $dst =~ /^(1|Yes)$/;
                } elsif ($place and $place =~ m{^[\w+-]+(/[\w+-]+)*$} and -e "/usr/share/zoneinfo/$place") {
                    # A camera with GPS and no zone: the zone of the position.
                    my ($there, $utc) = map {
                        local $ENV{TZ} = $_;
                        POSIX::tzset();
                        POSIX::mktime($sec, $min, $hour, $day, $mon - 1, $year - 1900, 0, 0, -1);
                    } $place, 'UTC0';
                    POSIX::tzset();
                    return undef unless defined $there and defined $utc;
                    $offset = ($utc - $there) / 60;
                } else {
                    return undef;
                }
                return sprintf '%s%s%02d:%02d', $date, $offset < 0 ? '-' : '+',
                    int(abs($offset) / 60), abs($offset) % 60;
            },
        },
    },
);

1;
